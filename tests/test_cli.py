"""CLI smoke tests via click's CliRunner (no network, no real DB writes)."""

from click.testing import CliRunner

from src.cli import _config_summary, cli


def test_config_summary_marks_unverified_tls():
    # The opt-out must be visible in the target listing — an honest marker,
    # matching the wording probes append to their result detail lines.
    assert _config_summary("https", {"url": "https://x"}) == "https://x"
    assert _config_summary("https", {"url": "https://x", "verify_tls": False}) == (
        "https://x (TLS trust not verified)"
    )


def test_list_frameworks():
    result = CliRunner().invoke(cli, ["list-frameworks"])
    assert result.exit_code == 0, result.output
    for key in (
        "iso27001", "nist-csf", "bnm-rmit", "cis-controls",
        "nist-ai-rmf", "iso42001", "genai-profile",
    ):
        assert key in result.output


def test_risk_command():
    result = CliRunner().invoke(cli, ["risk", "--likelihood", "4", "--impact", "5"])
    assert result.exit_code == 0, result.output
    assert "Critical" in result.output


def test_risk_with_residual_comparison():
    result = CliRunner().invoke(
        cli, ["risk", "-l", "4", "-i", "5", "--residual-likelihood", "2", "--residual-impact", "3"]
    )
    assert result.exit_code == 0, result.output
    assert "improved" in result.output


def test_risk_same_band_score_drop_is_improved():
    # 4x4=16 and 5x3=15 are both High: the band does not move, but the score
    # drops — an honest label must still say "improved", not "unchanged".
    result = CliRunner().invoke(
        cli, ["risk", "-l", "4", "-i", "4", "--residual-likelihood", "5", "--residual-impact", "3"]
    )
    assert result.exit_code == 0, result.output
    assert "improved" in result.output
    assert "unchanged" not in result.output


def test_risk_same_band_score_rise_is_worsened():
    # Mirror case: 5x3=15 -> 4x4=16 within High must read "worsened".
    result = CliRunner().invoke(
        cli, ["risk", "-l", "5", "-i", "3", "--residual-likelihood", "4", "--residual-impact", "4"]
    )
    assert result.exit_code == 0, result.output
    assert "worsened" in result.output


def test_risk_half_residual_pair_rejected():
    # One half of the residual pair is ambiguous — refuse instead of guessing.
    result = CliRunner().invoke(cli, ["risk", "-l", "4", "-i", "5", "--residual-likelihood", "2"])
    assert result.exit_code != 0
    assert "requires" in result.output

    result = CliRunner().invoke(cli, ["risk", "-l", "4", "-i", "5", "--residual-impact", "3"])
    assert result.exit_code != 0
    assert "requires" in result.output


def test_risk_rejects_out_of_scale():
    result = CliRunner().invoke(cli, ["risk", "-l", "9", "-i", "3"])
    assert result.exit_code != 0


def test_gap_analysis_end_to_end(tmp_path):
    states = tmp_path / "states.yaml"
    states.write_text("controls:\n  A.5.1: implemented\n  A.5.2: partial\n", encoding="utf-8")
    result = CliRunner().invoke(
        cli,
        ["gap-analysis", "--framework", "iso27001", "--input", str(states),
         "--out-dir", str(tmp_path / "reports"), "--format", "json"],
    )
    assert result.exit_code == 0, result.output
    assert "Wrote" in result.output
    assert (tmp_path / "reports").exists()
    assert any(p.suffix == ".json" for p in (tmp_path / "reports").iterdir())


def test_gap_analysis_unknown_framework(tmp_path):
    states = tmp_path / "states.yaml"
    states.write_text("controls:\n  A.5.1: implemented\n", encoding="utf-8")
    result = CliRunner().invoke(
        cli, ["gap-analysis", "--framework", "pci-dss", "--input", str(states)]
    )
    assert result.exit_code != 0
    assert "Unknown framework" in result.output


def test_map_command():
    result = CliRunner().invoke(cli, ["map", "A.8.5"])
    assert result.exit_code == 0, result.output
    assert "Suggested mappings" in result.output


def test_tpsa_end_to_end(tmp_path):
    answers = tmp_path / "answers.yaml"
    lines = ["responses:"]
    for qid in ("T-01", "T-02", "T-03", "T-04", "T-05", "T-06"):
        lines.append(f"  {qid}: 4")
    for qid in ("O-01", "O-02", "O-03", "O-04", "O-05"):
        lines.append(f"  {qid}: 4")
    for qid in ("C-01", "C-02", "C-03", "C-04"):
        lines.append(f"  {qid}: 4")
    answers.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli, ["tpsa", "--vendor", "Test Vendor", "--answers", str(answers),
              "--out-dir", str(tmp_path / "reports"), "--format", "json"]
    )
    assert result.exit_code == 0, result.output
    assert "4.0 / 5" in result.output
    assert (tmp_path / "reports").exists()
    assert any(p.suffix == ".json" for p in (tmp_path / "reports").iterdir())