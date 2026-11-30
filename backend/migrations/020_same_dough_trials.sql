CREATE TABLE pressing_rounds (
    code text PRIMARY KEY, study text NOT NULL REFERENCES release_studies(code),
    dough text NOT NULL REFERENCES dough_batches(code),
    phase text NOT NULL DEFAULT 'collecting' CHECK(phase IN ('collecting','queued','scored','void','released')),
    UNIQUE(code,study)
);
CREATE TABLE trial_pieces (
    ref text PRIMARY KEY, round_code text NOT NULL, study text NOT NULL, band text NOT NULL,
    arm text NOT NULL CHECK(arm IN ('baseline','candidate')),
    mold text NOT NULL REFERENCES press_inserts(code), mass_g integer NOT NULL CHECK(mass_g>0),
    stuck boolean NOT NULL,
    FOREIGN KEY(round_code,study) REFERENCES pressing_rounds(code,study),
    FOREIGN KEY(study,band) REFERENCES mass_bands(study,code)
);
CREATE TABLE round_breaks (
    round_code text PRIMARY KEY REFERENCES pressing_rounds(code),
    mixed_with text NOT NULL REFERENCES dough_batches(code),
    witness_note text NOT NULL, observed_by text NOT NULL REFERENCES users(username)
);
