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
        ("/api/v1/auth/register", "post"),
        ("/api/v1/auth/login", "post"),
        ("/api/v1/auth/me", "get"),
        ("/api/v1/auth/logout", "post"),
        ("/api/v1/auth/change-password", "post"),
        ("/api/v1/users/leaderboard", "get"),
        ("/api/v1/users/me/bets", "post"),
        ("/api/v1/users/me/bets", "get"),
        ("/api/v1/users/{id}/bets", "get"),
        ("/api/v1/matches", "get"),
        ("/api/v1/matches/{id}", "get"),
        ("/api/v1/basketball/players", "get"),
        ("/api/v1/basketball/injuries", "get"),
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
        "RegisterRequestDto",
        "LoginRequestDto",
        "ChangePasswordRequestDto",
        "AuthResponse",
        "UserProfileDto",
        "UserBet",
        "UserLeaderboardEntryDto",
        "PlaceUserBetDto",
        "PlacedUserBetResponse",
        "MatchWithDetailsDto",
        "MatchDetails",
        "FootballTeamStats",
        "FootballPreMatchElo",
        "BasketballTeamStats",
        "NbaPlayerStatsDto",
        "NbaPlayerInjuryDto",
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

    // Żaden schemat OpenAPI nie może ujawniać hasha hasła ani token_version.
    for (schema_name, schema_val) in schemas {
        if let Some(props) = schema_val["properties"].as_object() {
            assert!(
                !props.contains_key("password_hash"),
                "schemat {schema_name} nie może ujawniać pola password_hash"
            );
            assert!(
                !props.contains_key("token_version"),
                "schemat {schema_name} nie może ujawniać pola token_version"
            );
        }
    }

    let leaderboard_props = schemas["UserLeaderboardEntryDto"]["properties"]
        .as_object()
        .expect("brak properties w schemacie UserLeaderboardEntryDto");
    assert!(
        !leaderboard_props.contains_key("email"),
        "publiczny ranking typerów nie może ujawniać pola email"
    );

    // Schemat bezpieczeństwa JWT Bearer (przycisk Authorize w Swagger UI)
    let bearer_scheme = &spec["components"]["securitySchemes"]["bearer_auth"];
    assert_eq!(bearer_scheme["type"].as_str(), Some("http"));
    assert_eq!(bearer_scheme["scheme"].as_str(), Some("bearer"));
    assert_eq!(bearer_scheme["bearerFormat"].as_str(), Some("JWT"));

    for (path, method) in [
        ("/api/v1/auth/me", "get"),
        ("/api/v1/auth/logout", "post"),
        ("/api/v1/auth/change-password", "post"),
        ("/api/v1/users/me/bets", "post"),
        ("/api/v1/users/me/bets", "get"),
        ("/api/v1/users/{id}/bets", "get"),
    ] {
        let security = paths[path][method]["security"]
            .as_array()
            .unwrap_or_else(|| panic!("operacja {method} {path} powinna wymagać security"));
        assert!(
            security
                .iter()
                .any(|entry| entry.get("bearer_auth").is_some()),
            "operacja {method} {path} powinna wymagać schematu bearer_auth"
        );
    }

    let info_desc = spec["info"]["description"]
        .as_str()
        .expect("brak info.description w specyfikacji");
    for needle in [
        "FOOTBALL",
        "BASKETBALL",
        "TENNIS",
        "CS2",
        "HOCKEY",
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

    let match_dto_props = schemas["MatchWithDetailsDto"]["properties"]
        .as_object()
        .expect("brak properties w schemacie MatchWithDetailsDto");
    for field in [
        "competition_code",
        "home_short_code",
        "away_short_code",
        "external_ids",
    ] {
        assert!(
            match_dto_props.contains_key(field),
            "MatchWithDetailsDto powinno udostępniać pole {field}"
        );
    }

    let match_query_params = paths["/api/v1/matches"]["get"]["parameters"]
        .as_array()
        .expect("GET /api/v1/matches powinno deklarować parametry query");
    assert!(
        match_query_params
            .iter()
            .any(|p| p["name"].as_str() == Some("competition")),
        "GET /api/v1/matches powinno obsługiwać parametr competition"
    );

    let tags = spec["tags"]
        .as_array()
        .expect("brak listy tags w specyfikacji");
    assert_eq!(tags.len(), 9, "oczekiwano dokładnie 9 tagów w OpenAPI");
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
