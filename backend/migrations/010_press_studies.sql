CREATE TABLE press_inserts (
    code text PRIMARY KEY, label text NOT NULL, mold_family text NOT NULL
);
CREATE TABLE dough_batches (
    code text PRIMARY KEY, knead_slip text NOT NULL UNIQUE, rested_minutes integer NOT NULL CHECK(rested_minutes>0)
);
CREATE TABLE release_studies (
    code text PRIMARY KEY, alternative text NOT NULL REFERENCES press_inserts(code),
    baseline text NOT NULL REFERENCES press_inserts(code),
    release_seconds integer NOT NULL CHECK(release_seconds>0),
    CHECK(alternative<>baseline)
);
CREATE TABLE mass_bands (
    study text NOT NULL REFERENCES release_studies(code), code text NOT NULL,
    min_g integer NOT NULL CHECK(min_g>0), max_g integer NOT NULL CHECK(max_g>=min_g),
    PRIMARY KEY(study,code)
);
