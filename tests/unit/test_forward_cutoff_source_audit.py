from __future__ import annotations

from pathlib import Path

import pytest

from icml.domain.cutoff import FROZEN_CUTOFF, expected_month_count, next_month
from icml.operations.frozen_products import verify_products
from icml.operations.integral import audit_products
from icml.sectoral.integral import validate_bundle

ROOT = Path(__file__).resolve().parents[2]


def test_frozen_sectoral_reference_cannot_pose_as_forward_vintage():
    bundle = ROOT / "datos/2_procesamiento/sectorial_h16"
    reference = validate_bundle(bundle, cutoff=FROZEN_CUTOFF)
    assert reference["months"] == expected_month_count(last=FROZEN_CUTOFF)
    assert reference["input_output_sha256_verified"]
    with pytest.raises(ValueError, match="expected cutoff"):
        validate_bundle(bundle, cutoff=next_month(FROZEN_CUTOFF))


def test_frozen_eight_products_must_be_checked_at_the_reference_cutoff():
    catalog = {
        row["product"]: ROOT / row["path"]
        for row in verify_products(ROOT)["products"]
    }
    assert audit_products(catalog, cutoff=FROZEN_CUTOFF)["status"] == "PASS"
    invalid = audit_products(catalog, cutoff=next_month(FROZEN_CUTOFF))
    assert invalid["status"] == "FAIL"
    assert all(
        row["code"] == "invalid_key_or_month_coverage"
        for row in invalid["issues"]
    )


def test_frozen_h9_anchor_remains_a_reference_with_explicit_cutoff():
    from icml.operations.informality_lineage import audit_national_h9_lineage

    report = audit_national_h9_lineage(ROOT, cutoff=FROZEN_CUTOFF)
    assert report["status"] == "PASS"
    assert report["cutoff"] == FROZEN_CUTOFF
    assert report["lineage_source"] == "FROZEN_REFERENCE"


def test_regenerated_h9_lineage_retains_value_and_coverage_gates(tmp_path):
    import shutil

    import pandas as pd

    from icml.operations.informality_lineage import audit_national_h9_lineage

    recent_rel = "national_informality_monthly_2021_2026.csv"
    recent = tmp_path / "h5" / "candidates" / recent_rel
    national = tmp_path / "h6" / "02_nacionales.csv"
    for path in (recent, national):
        path.parent.mkdir(parents=True)
    shutil.copyfile(
        ROOT
        / "datos/2_procesamiento/fuentes_preparadas/informalidad"
        / recent_rel,
        recent,
    )
    shutil.copyfile(
        ROOT
        / "datos/2_procesamiento/parametros_congelados"
        / "informalidad_secuencia_h5_h6"
        / national.name,
        national,
    )
    argument = {"cutoff": FROZEN_CUTOFF, "regenerated": tmp_path}
    report = audit_national_h9_lineage(ROOT, **argument)
    assert report["status"] == "PASS"
    assert report["lineage_source"] == "REGENERATED_H5_H6"
    frame = pd.read_csv(recent)
    frame.at[frame.index[-1], "informality_rate_latent"] += 0.001
    frame.to_csv(recent, index=False)
    with pytest.raises(ValueError, match="latent rate differs"):
        audit_national_h9_lineage(ROOT, **argument)
    frame.iloc[:-1].to_csv(recent, index=False)
    with pytest.raises(ValueError, match="does not cover"):
        audit_national_h9_lineage(ROOT, **argument)
