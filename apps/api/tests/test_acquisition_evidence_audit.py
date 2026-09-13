from api.acquisition.evidence_audit import evidence_diff, preserve_non_text_inferences


def test_dry_run_preserves_official_and_photo_evidence() -> None:
    previous = {
        "property_type": "hdb_block",
        "furnishing": "furnished",
        "source_details": {
            "property_type": "hdb_block",
            "furnishing": "furnished",
            "fact_evidence": {
                "property_type": {"source": "official_lookup"},
                "furnishing": {"source": "photo_inference"},
            },
        },
    }
    reparsed = {"property_type": None, "furnishing": None, "source_details": {}}

    result = preserve_non_text_inferences(previous, reparsed)

    assert result["property_type"] == "hdb_block"
    assert result["furnishing"] == "furnished"
    assert result["source_details"]["fact_evidence"] == previous["source_details"][
        "fact_evidence"
    ]


def test_evidence_diff_reports_parser_owned_changes_only() -> None:
    previous = {
        "availability_text": "Ready to move",
        "max_occupants": None,
        "property_type": None,
        "furnishing": None,
        "source_details": {"tags": ["马上入住", "限男生"]},
    }
    reparsed = {
        "availability_text": None,
        "max_occupants": None,
        "property_type": None,
        "furnishing": None,
        "source_details": {"tags": []},
    }

    changes = evidence_diff(previous, reparsed)

    assert set(changes) == {"availability_text", "source_details"}
    assert changes["availability_text"] == {
        "before": "Ready to move",
        "after": None,
    }
