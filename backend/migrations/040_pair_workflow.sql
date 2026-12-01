-- Pairwise same-dough / same-gram-class protocol.
-- Two weighed pieces from the same dough seal and gram band are registered as
-- one pair before either is pressed with the two comparison inserts. A pair
-- with only one recorded judgment is interrupted: the original pair is voided
-- and a single replacement pair is issued (concurrent redo applications collapse
-- to that one replacement). Records of voided pairs are retained as archive only.

CREATE TABLE press_pairs (
    code text PRIMARY KEY,
    round_code text NOT NULL,
    study text NOT NULL,
    band text NOT NULL,
    dough text NOT NULL REFERENCES dough_batches(code),
    status text NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'complete', 'void')),
    redo_of text REFERENCES press_pairs(code),
    created_by text NOT NULL REFERENCES users(username),
    note text,
    void_reason text,
    voided_at timestamptz,
    completed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (round_code, study) REFERENCES pressing_rounds(code, study),
    FOREIGN KEY (study, band) REFERENCES mass_bands(study, code)
);

CREATE INDEX press_pairs_round_band_status_idx
    ON press_pairs(round_code, band, status);

-- At most one replacement pair may ever be issued for one interrupted original.
CREATE UNIQUE INDEX press_pairs_redo_one_ux
    ON press_pairs(redo_of) WHERE redo_of IS NOT NULL;

-- Every redo application is kept (including simultaneous ones from two hands),
-- but each original pair can point at only one issued replacement.
CREATE TABLE pair_redo_applications (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pair_code text NOT NULL REFERENCES press_pairs(code),
    requested_by text NOT NULL REFERENCES users(username),
    note text,
    replacement_code text REFERENCES press_pairs(code),
    requested_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX pair_redo_applications_pair_idx
    ON pair_redo_applications(pair_code, id);

-- Piece observations become pair-scoped: the two pieces are created at pair
-- registration with their identities and weights, while the stick judgment is
-- recorded after pressing. Voided-pair records stay in the table flagged
-- archived so late demold slips remain on file without entering statistics.
ALTER TABLE trial_pieces ADD COLUMN pair_code text REFERENCES press_pairs(code);
ALTER TABLE trial_pieces ALTER COLUMN stuck DROP NOT NULL;
ALTER TABLE trial_pieces ADD COLUMN outcome_at timestamptz;
ALTER TABLE trial_pieces ADD COLUMN archived boolean NOT NULL DEFAULT false;
ALTER TABLE trial_pieces ADD COLUMN archive_reason text;

CREATE UNIQUE INDEX trial_pieces_pair_arm_ux
    ON trial_pieces(pair_code, arm) WHERE pair_code IS NOT NULL;
CREATE INDEX trial_pieces_pair_idx ON trial_pieces(pair_code);

-- How many complete valid pairs fed each scored gram band.
ALTER TABLE band_posteriors ADD COLUMN valid_pairs integer;
