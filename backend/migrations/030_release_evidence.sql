CREATE TABLE band_posteriors (
    round_code text NOT NULL, study text NOT NULL, band text NOT NULL,
    wins_probability double precision NOT NULL CHECK(wins_probability BETWEEN 0 AND 1),
    baseline_n integer NOT NULL CHECK(baseline_n>=8), candidate_n integer NOT NULL CHECK(candidate_n>=8),
    baseline_stuck integer NOT NULL CHECK(baseline_stuck BETWEEN 0 AND baseline_n),
    candidate_stuck integer NOT NULL CHECK(candidate_stuck BETWEEN 0 AND candidate_n),
    predicted_clean_run double precision NOT NULL CHECK(predicted_clean_run BETWEEN 0 AND 1),
    PRIMARY KEY(round_code,band),
    FOREIGN KEY(round_code,study) REFERENCES pressing_rounds(code,study),
    FOREIGN KEY(study,band) REFERENCES mass_bands(study,code)
);
CREATE TABLE press_witnesses (
    round_code text PRIMARY KEY REFERENCES pressing_rounds(code), photo_ref text NOT NULL UNIQUE,
    actual_seconds integer NOT NULL CHECK(actual_seconds>0), clean_face boolean NOT NULL,
    observed_by text NOT NULL REFERENCES users(username)
);
CREATE TABLE insert_releases (
    round_code text PRIMARY KEY REFERENCES press_witnesses(round_code),
    card_ref text NOT NULL UNIQUE, released_by text NOT NULL REFERENCES users(username)
);
