-- Rozszerzenie ograniczeń dyscyplin o hokej na lodzie (HOCKEY) oraz indeks GIN pod deduplikację external_ids.

ALTER TABLE competitions
    DROP CONSTRAINT IF EXISTS competitions_sport_check,
    ADD CONSTRAINT competitions_sport_check
        CHECK (sport IN ('FOOTBALL', 'BASKETBALL', 'TENNIS', 'CS2', 'HOCKEY'));

ALTER TABLE participants
    DROP CONSTRAINT IF EXISTS participants_sport_check,
    ADD CONSTRAINT participants_sport_check
        CHECK (sport IN ('FOOTBALL', 'BASKETBALL', 'TENNIS', 'CS2', 'HOCKEY'));

ALTER TABLE prediction_models
    DROP CONSTRAINT IF EXISTS prediction_models_sport_check,
    ADD CONSTRAINT prediction_models_sport_check
        CHECK (sport IN ('FOOTBALL', 'BASKETBALL', 'TENNIS', 'CS2', 'HOCKEY', 'ALL'));

-- Indeks GIN przyspiesza Krok A deduplikacji (`external_ids @> ...`) w `store_matches`.
CREATE INDEX IF NOT EXISTS idx_matches_external_ids_gin ON matches USING GIN (external_ids);
