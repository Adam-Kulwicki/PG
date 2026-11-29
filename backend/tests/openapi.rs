use axum::{
    http::{header::CONTENT_TYPE, StatusCode},
    response::IntoResponse,
    Router,
};
use serde_json::Value;
use utoipa::OpenApi;

#[test]
fn openapi_spec_contains_all_endpoints_and_hides_agent_api_key() {
    let spec: Value = serde_json::to_value(backend::api::docs::ApiDoc::openapi())
        .expect("specyfikacja OpenAPI musi się serializować do JSON");

    let version = spec["openapi"]
        .as_str()
        .expect("brak pola openapi w specyfikacji");
    assert!(
        version.starts_with("3."),
        "nieoczekiwana wersja OpenAPI: {version}"
    );

    let paths = spec["paths"]
        .as_object()
        .expect("brak obiektu paths w specyfikacji");

    let expected_operations = [
        ("/health", "get"),
        ("/api/v1/matches", "get"),
        ("/api/v1/matches/{id}", "get"),
        ("/api/v1/agents", "get"),
        ("/api/v1/agents", "post"),
        ("/api/v1/agents/leaderboard", "get"),
        ("/api/v1/agents/{id}/bets", "get"),
        ("/api/v1/predictions", "post"),
        ("/api/v1/ingest/{sport}", "post"),
        ("/api/v1/simulation/settle", "post"),
        ("/api/v1/simulation/backtest", "post"),
        ("/api/v1/simulation/backtest", "get"),
        ("/api/v1/simulation/backtest/runs", "get"),
        ("/api/v1/simulation/backtest/runs/{run_id}", "get"),
        (
            "/api/v1/simulation/backtest/runs/{run_id}/leaderboard",
            "get",
        ),
        ("/api/v1/simulation/backtest/runs/{run_id}/bets", "get"),
    ];

    for (path, method) in expected_operations {
        let path_item = paths
            .get(path)
            .unwrap_or_else(|| panic!("brak ścieżki {path} w specyfikacji OpenAPI"));
        assert!(
            path_item.get(method).is_some(),
            "brak operacji {method} dla ścieżki {path}"
        );
    }

    let schemas = spec["components"]["schemas"]
        .as_object()
        .expect("brak components.schemas w specyfikacji");

    let expected_schemas = [
        "ErrorResponse",
        "HealthResponse",
        "MatchWithDetailsDto",
        "MatchDetails",
        "FootballTeamStats",
        "FootballPreMatchElo",
        "BasketballTeamStats",
        "Cs2MapResult",
        "Cs2Player",
        "Cs2PlayerStats",
        "Cs2VetoAction",
        "Agent",
        "CreateAgentDto",
        "AgentCreatedResponse",
        "LeaderboardEntryDto",
        "Bet",
        "Prediction",
        "CreatePredictionDto",
        "IngestStartedResponse",
        "SettleResponse",
        "BacktestParams",
        "BacktestPlan",
        "BacktestStatus",
        "VirtualBet",
        "BacktestLeaderboardEntry",
        "BacktestRunSummary",
        "BacktestReport",
    ];

    for name in expected_schemas {
        assert!(
            schemas.contains_key(name),
            "brak schematu {name} w components.schemas"
        );
    }

    let agent_props = schemas["Agent"]["properties"]
        .as_object()
        .expect("brak properties w schemacie Agent");
    assert!(
        !agent_props.contains_key("api_key"),
        "pole api_key nie może być ujawniane w schemacie Agent"
    );

    let info_desc = spec["info"]["description"]
        .as_str()
        .expect("brak info.description w specyfikacji");
    for needle in [
        "FOOTBALL",
        "BASKETBALL",
        "TENNIS",
        "CS2",
        "MARKET_AVG",
        "/ws/agent",
        "PLACE_BET",
        "GET_BANKROLL",
    ] {
        assert!(
            info_desc.contains(needle),
            "info.description powinno zawierać '{needle}'"
        );
    }

    for (path, method) in expected_operations {
        let summary = paths[path][method]["summary"]
            .as_str()
            .unwrap_or_default()
            .trim();
        assert!(
            !summary.is_empty(),
            "operacja {method} {path} powinna mieć niepuste pole summary"
        );
    }

    let tags = spec["tags"]
        .as_array()
        .expect("brak listy tags w specyfikacji");
    assert_eq!(tags.len(), 6, "oczekiwano dokładnie 6 tagów w OpenAPI");
}

#[test]
fn swagger_ui_merges_into_axum_router() {
    let _: Router<()> = Router::new().merge(backend::api::docs::swagger_ui());
}

#[tokio::test]
async fn swagger_custom_css_fixes_markdown_code_spacing() {
    let response = backend::api::docs::swagger_custom_css()
        .await
        .into_response();
    assert_eq!(response.status(), StatusCode::OK);
    assert_eq!(
        response
            .headers()
            .get(CONTENT_TYPE)
            .and_then(|v| v.to_str().ok()),
        Some("text/css; charset=utf-8")
    );

    let body = axum::body::to_bytes(response.into_body(), 64 * 1024)
        .await
        .expect("odczyt treści CSS nie może się nie udać");
    let css = std::str::from_utf8(&body).expect("CSS musi być poprawnym UTF-8");
    assert!(css.contains(".renderedMarkdown code"));
    assert!(css.contains("padding: 1px 6px"));
    assert!(css.contains("line-height: 1.75"));
}
