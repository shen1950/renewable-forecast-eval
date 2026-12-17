#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""renewable-forecast-eval 标准库单元测试（合成序列 + 手算校核）。

运行：python -m unittest discover -s tests -p "test_*.py" -v
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_DIR / "scripts" / "forecast_eval.py"


def csv_text(header, rows):
    lines = [",".join(str(h) for h in header)]
    for row in rows:
        lines.append(",".join(str(c) for c in row))
    return "\n".join(lines) + "\n"


def run_eval(csv_body, extra=(), want_json=True, suffix=".csv"):
    with tempfile.TemporaryDirectory() as td:
        inp = Path(td) / ("input" + suffix)
        inp.write_text(csv_body, encoding="utf-8")
        out_json = Path(td) / "out.json"
        args = [sys.executable, str(SCRIPT), str(inp)]
        args.extend(str(a) for a in extra)
        if want_json:
            args.extend(["--json", "--quiet", "--out-json", str(out_json)])
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")
        report = None
        if want_json and out_json.exists():
            report = json.loads(out_json.read_text(encoding="utf-8"))
        return proc, report


def rule_ids(report):
    return [f["rule_id"] for f in report["findings"]]


def find_rule(report, rule_id):
    return [f for f in report["findings"] if f["rule_id"] == rule_id]


BASIC_CSV = csv_text(
    ["time", "forecast", "actual"],
    [
        ["2026-01-01 00:00", 12, 10],
        ["2026-01-01 01:00", 18, 20],
        ["2026-01-01 02:00", 33, 30],
        ["2026-01-01 03:00", 38, 40],
    ],
)


def clean_header(extra=None):
    header = ["time", "site", "forecast", "actual", "capacity", "lead_time", "forecast_type"]
    if extra:
        header = header + list(extra)
    return header


def clean_rows():
    times = [
        "2026-01-01 00:00", "2026-01-01 01:00", "2026-01-01 02:00",
        "2026-01-01 03:00", "2026-01-01 04:00", "2026-01-01 05:00",
    ]
    actual = [20, 25, 22, 30, 28, 26]
    forecast = [21, 24, 23, 29, 27, 27]
    return [[times[i], "S1", forecast[i], actual[i], 100, 24, "day_ahead"] for i in range(6)]


CLEAN_CSV = csv_text(clean_header(), clean_rows())


class TestMetricsHandCalculated(unittest.TestCase):
    def test_basic_metrics(self):
        proc, rep = run_eval(BASIC_CSV, ["--capacity-mw", "100", "--accuracy-thresholds", "0.01,0.02,0.03,0.05"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(rep["schema"], "renewable-forecast-eval.report")
        o = rep["overall"]
        self.assertEqual(o["n"], 4)
        self.assertAlmostEqual(o["mae"], 2.25, places=9)
        self.assertAlmostEqual(o["rmse"], math.sqrt(21.0 / 4.0), places=9)
        self.assertAlmostEqual(o["nrmse"], math.sqrt(21.0 / 4.0) / 100.0, places=12)
        self.assertAlmostEqual(o["accuracy"], 1.0 - math.sqrt(21.0 / 4.0) / 100.0, places=12)
        self.assertAlmostEqual(o["accuracy_pct"], 100.0 * o["accuracy"], places=9)
        self.assertAlmostEqual(o["bias"], 0.25, places=9)
        self.assertAlmostEqual(o["bias_pct_cap"], 0.25, places=9)
        self.assertAlmostEqual(o["mape"], 11.25, places=9)
        self.assertEqual(o["mape_valid_n"], 4)
        self.assertEqual(o["mape_zero_n"], 0)
        self.assertAlmostEqual(o["correlation"], 0.9794901726592802, places=9)
        # 合格率：|e|=[2,2,3,2]，容量 100
        # 0.01→限值1：0/4；0.02→限值2：3/4；0.03→限值3：4/4；0.05→限值5：4/4
        self.assertAlmostEqual(o["qualified_rates"]["0.01"], 0.0, places=9)
        self.assertAlmostEqual(o["qualified_rates"]["0.02"], 0.75, places=9)
        self.assertAlmostEqual(o["qualified_rates"]["0.03"], 1.0, places=9)
        self.assertAlmostEqual(o["qualified_rates"]["0.05"], 1.0, places=9)
        self.assertAlmostEqual(o["qualified_rates_pct"]["0.02"], 75.0, places=9)
        # 持续基线：配对 3 个（第 2~4 行），持续误差 [-10,-10,-10]
        p = o["persistence"]
        self.assertEqual(p["n_pairs"], 3)
        self.assertAlmostEqual(p["rmse"], 10.0, places=9)
        self.assertAlmostEqual(p["mse"], 100.0, places=9)
        self.assertAlmostEqual(p["mse_forecast"], 17.0 / 3.0, places=9)
        self.assertAlmostEqual(p["skill_score"], 1.0 - (17.0 / 3.0) / 100.0, places=9)
        self.assertAlmostEqual(p["rmse_skill_score"], 1.0 - math.sqrt(17.0 / 3.0) / 10.0, places=9)
        # 默认窗口分组四段：00-06 四行有数据，其余空段不输出
        self.assertEqual(list(rep["by_time_window"].keys()), ["00:00-06:00"])
        self.assertEqual(rep["by_time_window"]["00:00-06:00"]["n"], 4)

    def test_mape_zero_protection(self):
        body = csv_text(
            ["time", "forecast", "actual"],
            [
                ["2026-01-01 00:00", 1, 0],
                ["2026-01-01 01:00", 22, 20],
                ["2026-01-01 02:00", 33, 30],
            ],
        )
        proc, rep = run_eval(body, ["--capacity-mw", "100"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        o = rep["overall"]
        self.assertAlmostEqual(o["mape"], 10.0, places=9)
        self.assertEqual(o["mape_valid_n"], 2)
        self.assertEqual(o["mape_zero_n"], 1)
        self.assertAlmostEqual(o["mae"], 2.0, places=9)
        self.assertAlmostEqual(o["rmse"], math.sqrt(14.0 / 3.0), places=9)

    def test_mape_eps_threshold(self):
        body = csv_text(
            ["time", "forecast", "actual"],
            [
                ["2026-01-01 00:00", 1, 0],
                ["2026-01-01 01:00", 22, 20],
                ["2026-01-01 02:00", 33, 30],
            ],
        )
        proc, rep = run_eval(body, ["--capacity-mw", "100", "--mape-zero-eps", "25"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        o = rep["overall"]
        self.assertAlmostEqual(o["mape"], 10.0, places=9)
        self.assertEqual(o["mape_valid_n"], 1)
        self.assertEqual(o["mape_zero_n"], 2)

    def test_per_row_capacity_column(self):
        body = csv_text(
            ["time", "forecast", "actual", "capacity"],
            [
                ["2026-01-01 00:00", 55, 50, 100],
                ["2026-01-01 01:00", 46, 40, 50],
            ],
        )
        proc, rep = run_eval(body, ["--accuracy-thresholds", "0.1"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        o = rep["overall"]
        self.assertAlmostEqual(o["capacity_mw"], 75.0, places=9)
        self.assertEqual(rep["parameters"]["capacity_source"], "column")
        # 第1行限值 10（误差5 合格），第2行限值 5（误差6 不合格）→ 0.5
        self.assertAlmostEqual(o["qualified_rates"]["0.1"], 0.5, places=9)
        self.assertNotIn("CAPACITY_MISSING", rule_ids(rep))

    def test_perfect_forecast_and_skill_score(self):
        body = csv_text(
            ["time", "forecast", "actual"],
            [
                ["2026-01-01 00:00", 10, 10],
                ["2026-01-01 01:00", 20, 20],
                ["2026-01-01 02:00", 30, 30],
            ],
        )
        proc, rep = run_eval(body, ["--capacity-mw", "100"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        o = rep["overall"]
        self.assertAlmostEqual(o["mae"], 0.0, places=12)
        self.assertAlmostEqual(o["rmse"], 0.0, places=12)
        self.assertAlmostEqual(o["nrmse"], 0.0, places=12)
        self.assertAlmostEqual(o["accuracy"], 1.0, places=12)
        self.assertAlmostEqual(o["bias"], 0.0, places=12)
        self.assertAlmostEqual(o["mape"], 0.0, places=12)
        self.assertAlmostEqual(o["correlation"], 1.0, places=12)
        for key in ("0.05", "0.1", "0.15", "0.2", "0.25"):
            self.assertAlmostEqual(o["qualified_rates"][key], 1.0, places=12)
        p = o["persistence"]
        self.assertEqual(p["n_pairs"], 2)
        self.assertAlmostEqual(p["rmse"], 10.0, places=9)
        self.assertAlmostEqual(p["skill_score"], 1.0, places=9)
        self.assertAlmostEqual(p["rmse_skill_score"], 1.0, places=9)
        self.assertIn("FORECAST_IDENTICAL_TO_ACTUAL", rule_ids(rep))
        # 仅有 warn 时默认 fail-on error 仍为 0；--fail-on warn 为 1
        proc2, _ = run_eval(body, ["--capacity-mw", "100", "--fail-on", "warn"])
        self.assertEqual(proc2.returncode, 1)

    def test_persistence_skill_score_hand(self):
        body = csv_text(
            ["time", "forecast", "actual"],
            [
                ["2026-01-01 00:00", 12, 10],
                ["2026-01-01 01:00", 22, 20],
                ["2026-01-01 02:00", 28, 30],
            ],
        )
        proc, rep = run_eval(body, ["--capacity-mw", "100"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        o = rep["overall"]
        self.assertAlmostEqual(o["mae"], 2.0, places=9)
        self.assertAlmostEqual(o["rmse"], 2.0, places=9)
        p = o["persistence"]
        self.assertEqual(p["n_pairs"], 2)
        self.assertAlmostEqual(p["mse_forecast"], 4.0, places=9)
        self.assertAlmostEqual(p["mse"], 100.0, places=9)
        self.assertAlmostEqual(p["skill_score"], 0.96, places=9)
        self.assertAlmostEqual(p["rmse_skill_score"], 0.8, places=9)

    def test_persistence_constant_actual_zero_mse_baseline(self):
        body = csv_text(
            ["time", "forecast", "actual"],
            [
                ["2026-01-01 00:00", 10, 10],
                ["2026-01-01 01:00", 12, 10],
                ["2026-01-01 02:00", 11, 10],
            ],
        )
        proc, rep = run_eval(body, ["--capacity-mw", "100"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        p = rep["overall"]["persistence"]
        self.assertAlmostEqual(p["mse"], 0.0, places=12)
        self.assertIsNone(p["skill_score"])
        self.assertIsNone(p["rmse_skill_score"])

    def test_capacity_fallback_when_missing(self):
        proc, rep = run_eval(BASIC_CSV)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        o = rep["overall"]
        # 回退容量 = max(actual) = 40
        self.assertEqual(rep["summary"]["capacity_source"], "fallback_max_actual")
        self.assertAlmostEqual(o["capacity_mw"], 40.0, places=9)
        self.assertAlmostEqual(o["nrmse"], o["rmse"] / 40.0, places=12)
        ids = rule_ids(rep)
        self.assertIn("CAPACITY_MISSING", ids)
        self.assertIn("LEAD_TIME_MISSING", ids)
        self.assertIn("FORECAST_TYPE_MISSING", ids)
        self.assertIn("SITE_MISSING", ids)
        cap_finding = find_rule(rep, "CAPACITY_MISSING")[0]
        self.assertEqual(cap_finding["severity"], "warn")
        self.assertEqual(find_rule(rep, "LEAD_TIME_MISSING")[0]["severity"], "warn")


class TestGrouping(unittest.TestCase):
    def test_by_site(self):
        body = csv_text(
            ["time", "site", "forecast", "actual"],
            [
                ["2026-01-01 00:00", "A", 12, 10],
                ["2026-01-01 01:00", "A", 18, 20],
                ["2026-01-01 00:00", "B", 50, 40],
                ["2026-01-01 01:00", "B", 60, 70],
            ],
        )
        proc, rep = run_eval(body, ["--capacity-mw", "100"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(sorted(rep["by_site"].keys()), ["A", "B"])
        self.assertEqual(rep["summary"]["n_sites"], 2)
        self.assertEqual(rep["by_site"]["A"]["n"], 2)
        self.assertAlmostEqual(rep["by_site"]["A"]["mae"], 2.0, places=9)
        self.assertAlmostEqual(rep["by_site"]["B"]["mae"], 10.0, places=9)
        self.assertEqual(rep["overall"]["n"], 4)
        # 站内持续基线：每站第 1 行无配对，第 2 行有配对
        self.assertEqual(rep["by_site"]["A"]["persistence"]["n_pairs"], 1)
        self.assertEqual(rep["by_site"]["B"]["persistence"]["n_pairs"], 1)
        self.assertAlmostEqual(rep["by_site"]["A"]["persistence"]["rmse"], 10.0, places=9)
        self.assertAlmostEqual(rep["by_site"]["B"]["persistence"]["rmse"], 30.0, places=9)
        # 全局持续配对误差 [-10, +30] → RMSE=sqrt(500)
        self.assertAlmostEqual(rep["overall"]["persistence"]["rmse"], math.sqrt(500.0), places=9)

    def test_by_day_and_time_window(self):
        body = csv_text(
            ["time", "forecast", "actual"],
            [
                ["2026-01-01 05:00", 11, 10],
                ["2026-01-01 07:00", 19, 20],
                ["2026-01-02 13:00", 31, 30],
                ["2026-01-02 19:00", 39, 40],
            ],
        )
        proc, rep = run_eval(body, ["--capacity-mw", "100"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(sorted(rep["by_day"].keys()), ["2026-01-01", "2026-01-02"])
        self.assertEqual(rep["by_day"]["2026-01-01"]["n"], 2)
        self.assertEqual(rep["by_day"]["2026-01-02"]["n"], 2)
        self.assertEqual(
            list(rep["by_time_window"].keys()),
            ["00:00-06:00", "06:00-12:00", "12:00-18:00", "18:00-24:00"],
        )
        for key in ("00:00-06:00", "06:00-12:00", "12:00-18:00", "18:00-24:00"):
            self.assertEqual(rep["by_time_window"][key]["n"], 1)
        self.assertAlmostEqual(rep["by_time_window"]["00:00-06:00"]["mae"], 1.0, places=9)

    def test_custom_window_and_outside(self):
        body = csv_text(
            ["time", "forecast", "actual"],
            [
                ["2026-01-01 05:00", 11, 10],
                ["2026-01-01 07:00", 19, 20],
                ["2026-01-01 13:00", 31, 30],
            ],
        )
        proc, rep = run_eval(body, ["--capacity-mw", "100", "--window", "06:00-12:00"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(list(rep["by_time_window"].keys()), ["06:00-12:00", "outside"])
        self.assertEqual(rep["by_time_window"]["06:00-12:00"]["n"], 1)
        self.assertEqual(rep["by_time_window"]["outside"]["n"], 2)

    def test_custom_column_names(self):
        body = csv_text(
            ["时刻", "预测", "实测", "场站"],
            [
                ["2026-01-01 00:00", 12, 10, "风场甲"],
                ["2026-01-01 01:00", 18, 20, "风场甲"],
            ],
        )
        proc, rep = run_eval(
            body,
            ["--capacity-mw", "100", "--time-col", "时刻", "--pred-col", "预测", "--actual-col", "实测", "--site-col", "场站"],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(rep["parameters"]["columns"]["time"], "时刻")
        self.assertEqual(rep["parameters"]["columns"]["forecast"], "预测")
        self.assertEqual(rep["parameters"]["columns"]["actual"], "实测")
        self.assertIn("风场甲", rep["by_site"])
        self.assertAlmostEqual(rep["by_site"]["风场甲"]["mae"], 2.0, places=9)

    def test_directional_metrics(self):
        body = csv_text(
            ["time", "forecast", "actual"],
            [
                ["2026-01-01 00:00", 11, 10],
                ["2026-01-01 01:00", 21, 20],
                ["2026-01-01 02:00", 14, 15],
                ["2026-01-01 03:00", 26, 25],
            ],
        )
        proc, rep = run_eval(body, ["--capacity-mw", "100", "--direction"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        d = rep["overall"]["directional"]
        self.assertEqual(d["n_pairs"], 3)
        self.assertAlmostEqual(d["accuracy"], 1.0, places=9)
        self.assertEqual(d["confusion"]["up"]["up"], 2)
        self.assertEqual(d["confusion"]["down"]["down"], 1)
        self.assertEqual(d["confusion"]["flat"]["flat"], 0)
        # 未开启时不应出现 directional 字段
        proc2, rep2 = run_eval(body, ["--capacity-mw", "100"])
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertNotIn("directional", rep2["overall"])


class TestLeakageHeuristics(unittest.TestCase):
    def test_clean_data_no_findings(self):
        self.assertEqual(run_eval(CLEAN_CSV)[0].returncode, 0)
        proc, rep = run_eval(CLEAN_CSV, ["--fail-on", "warn"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(rep["findings"], [])
        self.assertEqual(rep["summary"]["verdict"], "pass")
        self.assertEqual(rep["summary"]["n_rows_evaluated"], 6)
        self.assertEqual(rep["by_site"]["S1"]["n"], 6)

    def test_clean_with_benign_features_no_false_positive(self):
        rows = clean_rows()
        temp = [5, 8, 4, 7, 3, 6]
        wind = [9, 2, 8, 3, 7, 1]
        body = csv_text(clean_header(["temperature", "wind_speed"]), [rows[i] + [temp[i], wind[i]] for i in range(6)])
        proc, rep = run_eval(body, ["--fail-on", "warn"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(rep["findings"], [])
        self.assertEqual(rep["parameters"]["columns"]["features"], ["temperature", "wind_speed"])

    def test_feature_name_leak_and_identity(self):
        rows = clean_rows()
        body = csv_text(clean_header(["actual_obs"]), [rows[i] + [rows[i][3]] for i in range(6)])
        proc, rep = run_eval(body)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        ids = rule_ids(rep)
        self.assertIn("FEATURE_TARGET_LEAK", ids)
        self.assertIn("FEATURE_MATCHES_ACTUAL", ids)
        match = find_rule(rep, "FEATURE_MATCHES_ACTUAL")[0]
        self.assertEqual(match["severity"], "error")
        self.assertEqual(match["location"]["column"], "actual_obs")
        self.assertEqual(match["location"]["row_count"], 6)
        self.assertTrue(match["heuristic"])

    def test_feature_high_corr_actual(self):
        rows = clean_rows()
        proxy = [r[3] * 2 + 1 for r in rows]
        body = csv_text(clean_header(["proxy_feature"]), [rows[i] + [proxy[i]] for i in range(6)])
        proc, rep = run_eval(body, ["--fail-on", "warn"])
        self.assertEqual(proc.returncode, 1, proc.stderr)
        ids = rule_ids(rep)
        self.assertIn("FEATURE_HIGH_CORR_ACTUAL", ids)
        self.assertNotIn("FEATURE_MATCHES_ACTUAL", ids)
        self.assertNotIn("FEATURE_TARGET_LEAK", ids)

    def test_feature_cols_restricts_auto_detection(self):
        rows = clean_rows()
        body = csv_text(clean_header(["actual_obs", "temperature"]), [rows[i] + [rows[i][3], 5 + i] for i in range(6)])
        proc, rep = run_eval(body, ["--feature-cols", "temperature", "--fail-on", "warn"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(rule_ids(rep), [])
        self.assertEqual(rep["parameters"]["columns"]["features"], ["temperature"])

    def test_time_duplicate_and_out_of_order(self):
        rows = clean_rows()[:4]
        rows[2][0] = "2026-01-01 01:00"  # duplicate
        rows[3][0] = "2026-01-01 00:00"  # out of order relative to prev 01:00
        body = csv_text(clean_header(), rows)
        proc, rep = run_eval(body)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        ids = rule_ids(rep)
        self.assertIn("TIME_DUPLICATE", ids)
        self.assertIn("TIME_OUT_OF_ORDER", ids)
        dup = find_rule(rep, "TIME_DUPLICATE")[0]
        self.assertEqual(dup["severity"], "warn")
        self.assertIn(3, dup["location"]["rows"])
        self.assertIn(2, dup["location"]["rows"])
        ooo = find_rule(rep, "TIME_OUT_OF_ORDER")[0]
        self.assertIn(4, ooo["location"]["rows"])

    def test_split_no_overlap_clean(self):
        rows = clean_rows()[:4]
        for i in range(4):
            rows[i] = rows[i] + ["train" if i < 2 else "test"]
        body = csv_text(clean_header(["split"]), rows)
        proc, rep = run_eval(body, ["--fail-on", "warn"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(rule_ids(rep), [])

    def test_split_time_overlap_error(self):
        rows = clean_rows()[:4]
        splits = ["train", "test", "train", "test"]
        for i in range(4):
            rows[i] = rows[i] + [splits[i]]
        # train 时间 00:00, 02:00；test 时间 01:00, 03:00 → 区间交叉
        body = csv_text(clean_header(["split"]), rows)
        proc, rep = run_eval(body)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        overlap = find_rule(rep, "SPLIT_TIME_OVERLAP")
        self.assertEqual(len(overlap), 1)
        self.assertEqual(overlap[0]["severity"], "error")
        self.assertEqual(overlap[0]["detail"]["sites"][0]["exact_duplicate_times"], 0)

    def test_split_exact_duplicate_time(self):
        rows = clean_rows()[:4]
        rows[2][0] = "2026-01-01 01:00"  # test 行与 train 行时间相同
        splits = ["train", "train", "test", "test"]
        for i in range(4):
            rows[i] = rows[i] + [splits[i]]
        body = csv_text(clean_header(["split"]), rows)
        proc, rep = run_eval(body)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        overlap = find_rule(rep, "SPLIT_TIME_OVERLAP")
        self.assertTrue(overlap)
        self.assertEqual(overlap[0]["detail"]["sites"][0]["exact_duplicate_times"], 1)
        self.assertIn("TIME_DUPLICATE", rule_ids(rep))

    def test_norm_param_cross_split(self):
        rows = clean_rows()[:4]
        splits = ["train", "train", "test", "test"]
        for i in range(4):
            rows[i] = rows[i] + [splits[i], 0.5]
        body = csv_text(clean_header(["split", "norm_mean"]), rows)
        proc, rep = run_eval(body, ["--fail-on", "warn"])
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("NORM_PARAM_CROSS_SPLIT", rule_ids(rep))
        cross = find_rule(rep, "NORM_PARAM_CROSS_SPLIT")[0]
        self.assertEqual(cross["severity"], "warn")
        self.assertEqual(cross["location"]["column"], "norm_mean")

    def test_norm_param_split_dependent(self):
        rows = clean_rows()[:4]
        splits = ["train", "train", "test", "test"]
        for i in range(4):
            rows[i] = rows[i] + [splits[i], 0.2 if splits[i] == "train" else 0.8]
        body = csv_text(clean_header(["split", "norm_mean"]), rows)
        proc, rep = run_eval(body)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        ids = rule_ids(rep)
        self.assertIn("NORM_PARAM_SPLIT_DEPENDENT", ids)
        self.assertNotIn("NORM_PARAM_CROSS_SPLIT", ids)

    def test_norm_param_without_split(self):
        rows = clean_rows()[:4]
        for i in range(4):
            rows[i] = rows[i] + [0.5]
        body = csv_text(clean_header(["norm_mean"]), rows)
        proc, rep = run_eval(body)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("NORM_PARAM_UNVERIFIED", rule_ids(rep))

    def test_norm_cols_explicit(self):
        rows = clean_rows()[:4]
        splits = ["train", "train", "test", "test"]
        for i in range(4):
            rows[i] = rows[i] + [splits[i], 0.5]
        body = csv_text(clean_header(["split", "offset_param"]), rows)
        proc, rep = run_eval(body, ["--norm-cols", "offset_param"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("NORM_PARAM_CROSS_SPLIT", rule_ids(rep))
        self.assertEqual(rep["parameters"]["columns"]["norm_params"], ["offset_param"])

    def test_value_negative_and_exceeds_capacity(self):
        rows = clean_rows()[:3]
        rows[0][2] = -5
        rows[1][3] = 120
        body = csv_text(clean_header(), rows)
        proc, rep = run_eval(body)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        ids = rule_ids(rep)
        self.assertIn("VALUE_NEGATIVE", ids)
        self.assertIn("VALUE_EXCEEDS_CAPACITY", ids)
        self.assertEqual(find_rule(rep, "VALUE_NEGATIVE")[0]["location"]["rows"], [1])
        self.assertEqual(find_rule(rep, "VALUE_EXCEEDS_CAPACITY")[0]["location"]["rows"], [2])

    def test_invalid_numeric_and_unparseable_time_rows(self):
        body = csv_text(
            ["time", "forecast", "actual"],
            [
                ["2026-01-01 00:00", 11, 10],
                ["2026-01-01 01:00", 20, "abc"],
                ["not-a-time", 31, 30],
            ],
        )
        proc, rep = run_eval(body, ["--capacity-mw", "100"])
        self.assertEqual(proc.returncode, 1, proc.stderr)  # TIME_UNPARSEABLE 为 error
        self.assertEqual(rep["summary"]["n_rows_total"], 3)
        self.assertEqual(rep["summary"]["n_rows_evaluated"], 1)
        ids = rule_ids(rep)
        self.assertIn("VALUE_MISSING_OR_INVALID", ids)
        self.assertIn("TIME_UNPARSEABLE", ids)
        self.assertEqual(find_rule(rep, "VALUE_MISSING_OR_INVALID")[0]["location"]["rows"], [2])
        self.assertEqual(find_rule(rep, "TIME_UNPARSEABLE")[0]["location"]["rows"], [3])

    def test_site_missing_value_and_partial_lead_capacity(self):
        body = csv_text(
            ["time", "site", "forecast", "actual", "capacity", "lead_time"],
            [
                ["2026-01-01 00:00", "S1", 11, 10, 100, 24],
                ["2026-01-01 01:00", "", 21, 20, "", ""],
            ],
        )
        proc, rep = run_eval(body, ["--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        ids = rule_ids(rep)
        self.assertIn("SITE_MISSING_VALUE", ids)
        self.assertIn("CAPACITY_ROW_MISSING", ids)
        self.assertIn("LEAD_TIME_ROW_MISSING", ids)
        self.assertIn("(missing)", rep["by_site"])
        # 第 2 行容量回退 max(actual)=20 → 两行容量均值 (100+20)/2=60
        self.assertAlmostEqual(rep["overall"]["capacity_mw"], 60.0, places=9)


class TestInputErrorsAndCli(unittest.TestCase):
    def test_empty_file(self):
        proc, _ = run_eval("", want_json=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("空文件", proc.stderr)

    def test_header_only(self):
        proc, _ = run_eval("time,forecast,actual\n", want_json=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("没有数据行", proc.stderr)

    def test_missing_required_column(self):
        proc, _ = run_eval("time,forecast\n2026-01-01 00:00,10\n", want_json=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("actual", proc.stderr)

    def test_missing_time_column(self):
        proc, _ = run_eval("when,forecast,actual\n2026-01-01 00:00,10,10\n", want_json=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("time", proc.stderr)

    def test_row_width_mismatch(self):
        proc, _ = run_eval("time,forecast,actual\n2026-01-01 00:00,10\n", want_json=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("字段数", proc.stderr)

    def test_unclosed_quote_malformed(self):
        proc, _ = run_eval('time,forecast,actual\n"2026-01-01 00:00,10,10\n', want_json=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("CSV 格式错误", proc.stderr)

    def test_nonexistent_file(self):
        with tempfile.TemporaryDirectory() as td:
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), str(Path(td) / "nope.csv")],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("不存在", proc.stderr)

    def test_bad_threshold_and_window_and_capacity(self):
        for extra in (
            ["--accuracy-thresholds", "abc"],
            ["--accuracy-thresholds", "0"],
            ["--accuracy-thresholds", "1.5"],
            ["--window", "bad"],
            ["--window", "12:00-06:00"],
            ["--window", "25:00-26:00"],
            ["--capacity-mw", "0"],
            ["--capacity-mw", "-5"],
            ["--time-col", "missing_col"],
            ["--lead-time", "-1"],
            ["--direction-deadband", "-0.1"],
        ):
            with self.subTest(extra=extra):
                proc, _ = run_eval(BASIC_CSV, extra, want_json=False)
                self.assertEqual(proc.returncode, 2, proc.stderr)

    def test_same_pred_and_actual_column(self):
        body = "time,forecast\n2026-01-01 00:00,10\n"
        proc, _ = run_eval(body, ["--pred-col", "forecast", "--actual-col", "forecast"], want_json=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("同一列", proc.stderr)

    def test_all_rows_invalid_exit_2(self):
        body = csv_text(
            ["time", "forecast", "actual"],
            [
                ["2026-01-01 00:00", "x", 10],
                ["2026-01-01 01:00", 20, "y"],
            ],
        )
        proc, _ = run_eval(body, want_json=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("无法评测", proc.stderr)

    def test_json_stdout_and_out_files(self):
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "in.csv"
            inp.write_text(CLEAN_CSV, encoding="utf-8")
            out_json = Path(td) / "nested" / "r.json"
            out_md = Path(td) / "nested" / "r.md"
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), str(inp), "--json", "--out-json", str(out_json), "--out-md", str(out_md)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            parsed = json.loads(proc.stdout)
            self.assertEqual(parsed["schema"], "renewable-forecast-eval.report")
            self.assertTrue(out_json.exists())
            self.assertTrue(out_md.exists())
            md = out_md.read_text(encoding="utf-8")
            self.assertIn("# 风光出力预测评测报告", md)
            self.assertIn("总体结论", md)
            self.assertIn("合格率", md)
            self.assertIn("持续预测基线对比", md)

    def test_quiet_and_markdown_stdout(self):
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "in.csv"
            inp.write_text(BASIC_CSV, encoding="utf-8")
            out_json = Path(td) / "r.json"
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), str(inp), "--quiet", "--out-json", str(out_json), "--capacity-mw", "100"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stdout.strip(), "")
            self.assertTrue(out_json.exists())
            proc_md = subprocess.run(
                [sys.executable, str(SCRIPT), str(inp), "--capacity-mw", "100"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(proc_md.returncode, 0, proc_md.stderr)
            self.assertIn("# 风光出力预测评测报告", proc_md.stdout)
            self.assertIn("`LEAD_TIME_MISSING`", proc_md.stdout)

    def test_fail_on_thresholds_and_exit_codes(self):
        # 仅 warn（缺容量）无 error：默认 fail-on error → 0；warn/info → 1；never → 0
        rows = clean_rows()[:3]
        rows = [[r[0], r[1], r[2], r[3], r[5], r[6]] for r in rows]
        body = csv_text(["time", "site", "forecast", "actual", "lead_time", "forecast_type"], rows)
        proc, rep = run_eval(body)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(rep["summary"]["severity_counts"], {"error": 0, "warn": 1, "info": 0})
        proc_warn, _ = run_eval(body, ["--fail-on", "warn"])
        self.assertEqual(proc_warn.returncode, 1)
        proc_info, _ = run_eval(body, ["--fail-on", "info"])
        self.assertEqual(proc_info.returncode, 1)
        proc_never, _ = run_eval(body, ["--fail-on", "never"])
        self.assertEqual(proc_never.returncode, 0)
        # 含 error 时默认 fail-on error → 1；never → 0
        leak_rows = clean_rows()[:3]
        for i in range(3):
            leak_rows[i] = leak_rows[i] + [leak_rows[i][3]]
        body_leak = csv_text(clean_header(["actual_copy"]), leak_rows)
        proc_leak, rep_leak = run_eval(body_leak)
        self.assertEqual(proc_leak.returncode, 1, proc_leak.stderr)
        self.assertEqual(rep_leak["summary"]["verdict"], "fail")
        proc_leak_never, _ = run_eval(body_leak, ["--fail-on", "never"])
        self.assertEqual(proc_leak_never.returncode, 0)
        # 干净数据：fail-on info 也是 0
        proc_clean, _ = run_eval(CLEAN_CSV, ["--fail-on", "info"])
        self.assertEqual(proc_clean.returncode, 0, proc_clean.stderr)


if __name__ == "__main__":
    unittest.main()
