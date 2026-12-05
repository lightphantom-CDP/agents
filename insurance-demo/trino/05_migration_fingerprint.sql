-- Migration acceptance check: run in BOTH environments (old and new) and compare.
-- Same claims count + same fingerprint = identical warehouse decisions for every claim.
-- Covers the fields lookup_claim_features uses to compute suggested_outcome.
-- Money columns and feature_built_at are excluded: they can print differently across
-- Trino versions or change on every build.

SELECT count(*) AS claims,
       checksum(concat_ws('|', claim_id, claim_outcome, denial_reasons,
         CAST(waiting_period_violation       AS varchar),
         CAST(missing_prior_auth_flag        AS varchar),
         CAST(experimental_not_covered_flag  AS varchar),
         CAST(maternity_not_covered_flag     AS varchar),
         CAST(mental_health_not_covered_flag AS varchar),
         CAST(policy_inactive_flag           AS varchar),
         CAST(undisclosed_pre_existing_flag  AS varchar))) AS fingerprint
FROM hive.insurance_leo_trino.claim_features_v1;

-- If the fingerprint differs, narrow it down:
SELECT claim_outcome, count(*) AS claims
FROM hive.insurance_leo_trino.claim_features_v1
GROUP BY 1
ORDER BY 1;

-- Demo claims: expect rejected, approved, partial_approval, manual_review
SELECT claim_id, claim_outcome, undisclosed_pre_existing_flag,
       waiting_period_violation, missing_prior_auth_flag, denial_reasons
FROM hive.insurance_leo_trino.claim_features_v1
WHERE claim_id IN ('CLM-50021', 'CLM-50005', 'CLM-50003', 'CLM-50001')
ORDER BY claim_id;

-- Table format and location (record this from the OLD environment)
SHOW CREATE TABLE hive.insurance_leo_trino.claim_features_v1;
