import os
import sqlite3
import json
import pytest
from src.config import settings, SdrType, SdrRole
from src.earfcn_validator import validate_earfcn, get_earfcn_info
from src.result_parser import parse_database, resolve_operator
from src.neighbor_analyzer import extract_neighbors_from_cell, analyze_neighbor_map, get_unscanned_earfcns

def test_config_derivation():
    # Verify default config derivations
    assert settings.driver == "soapy"
    assert settings.antenna == "LNAH" if settings.SDR_ROLE == SdrRole.HIGH else "LNAW"

def test_earfcn_validator():
    # Test valid band 3 EARFCN
    band, freq = get_earfcn_info(1300)
    assert band == 3
    assert freq == 1815.0

    # Test validator with LimeSDR limits
    is_valid, msg, band, freq = validate_earfcn(1300)
    if settings.SDR_ROLE == SdrRole.HIGH:
        assert is_valid is True
        assert band == 3
    else:
        assert is_valid is False  # low band role rejects 1.8GHz

    # Test invalid EARFCN
    is_valid, msg, band, freq = validate_earfcn(99999)
    assert is_valid is False

def test_operator_resolution():
    assert resolve_operator("28601") == "Turkcell"
    assert resolve_operator("28602") == "Vodafone"
    assert resolve_operator("28603") == "Türk Telekom"
    assert resolve_operator("99999") == "Bilinmeyen"

def test_sqlite_result_parser(tmp_path):
    # Create mock SQLite database
    db_file = str(tmp_path / "test_cells.sqlite")
    conn = sqlite3.connect(db_file)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE cells (
            earfcn integer NOT NULL UNIQUE,
            band TEXT,
            time timestamp,
            rsrp TEXT,
            mib TEXT,
            sib1 TEXT,
            sib2 TEXT,
            sib3 TEXT,
            sib4 TEXT,
            sib5 TEXT,
            sib6 TEXT,
            sib7 TEXT,
            sib8 TEXT,
            sib9 TEXT,
            sib10 TEXT,
            sib11 TEXT,
            sib12 TEXT,
            sib13 TEXT
        )
    """)
    
    # Mock sib1 data
    sib1_data = {
        "cellAccessRelatedInfo": {
            "cellIdentity": "0000000000000000000000001010", # 10 decimal
            "trackingAreaCode": "0000000000001111", # 15 decimal
            "plmn-IdentityList": [
                {
                    "plmn-Identity": {
                        "mcc": [2, 8, 6],
                        "mnc": [0, 1]
                    }
                }
            ]
        }
    }
    
    # Mock sib5 data with 2 inter-freq neighbors
    sib5_data = {
        "interFreqCarrierFreqList": [
            {
                "dl-CarrierFreq": 2850,
                "cellReselectionPriority": 5
            },
            {
                "dl-CarrierFreq": 6400,
                "cellReselectionPriority": 4
            }
        ]
    }

    cursor.execute("""
        INSERT INTO cells (earfcn, band, rsrp, sib1, sib5)
        VALUES (?, ?, ?, ?, ?)
    """, (1300, "3", "-85", json.dumps(sib1_data), json.dumps(sib5_data)))
    conn.commit()
    conn.close()

    # Parse database
    cells = parse_database(db_file)
    assert len(cells) == 1
    cell = cells[0]
    assert cell["earfcn"] == 1300
    assert cell["cell_id"] == 10
    assert cell["pci"] == 10  # 10 % 504
    assert cell["tac"] == 15
    assert cell["plmn"] == "286-01"
    assert cell["operator_name"] == "Turkcell"
    assert cell["rsrp"] == -85.0
    assert "SIB1" in cell["sibs_decoded"]
    assert "SIB5" in cell["sibs_decoded"]

def test_neighbor_analyzer():
    # Setup parsed cell structures
    cell_a = {
        "earfcn": 1300,
        "band": 3,
        "freq_mhz": 1815.0,
        "pci": 10,
        "cell_id": 10,
        "plmn": "286-01",
        "operator_name": "Turkcell",
        "tac": 15,
        "rsrp": -85.0,
        "bandwidth": "20MHz",
        "sibs_decoded": ["SIB1", "SIB5"],
        "raw_sibs": {
            "sib5": {
                "interFreqCarrierFreqList": [
                    {"dl-CarrierFreq": 2850, "cellReselectionPriority": 5}
                ]
            }
        }
    }

    cells = [cell_a]

    # Test unscanned extraction
    unscanned = get_unscanned_earfcns(cells)
    assert unscanned == [2850]

    # Test neighbor relationship analyzer
    relations = analyze_neighbor_map(cells)
    assert len(relations) == 1
    rel = relations[0]
    assert rel["cell_a"] == "1300 (PCI 10)"
    assert rel["cell_b"] == "2850 (Taranmamis)"
    assert rel["direction"] == "→"
    assert rel["relation_type"] == "Unscanned"
