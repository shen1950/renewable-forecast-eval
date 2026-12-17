#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""renewable-forecast-eval: 风光出力预测评测与防数据泄漏检查（纯 Python 标准库）。

用法示例：
    python scripts/forecast_eval.py data.csv --capacity-mw 100 --out-md report.md
    python scripts/forecast_eval.py data.csv --capacity-mw 100 --json --fail-on warn
    python scripts/forecast_eval.py data.csv --window "06:00-18:00" --direction

退出码：0 = 完成且未达到 --fail-on 阈值的发现；1 = 存在达到阈值的发现；2 = 参数/输入错误。
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

TOOL_NAME = "renewable-forecast-eval"
TOOL_VERSION = "1.0.0"
SCHEMA_NAME = "renewable-forecast-eval.report"
SCHEMA_VERSION = "1.0"

SEVERITY_RANK = {"info": 1, "warn": 2, "error": 3}
FAIL_ON_CHOICES = ("error", "warn", "info", "never")

DEFAULT_THRESHOLDS = (0.05, 0.10, 0.15, 0.20, 0.25)
DEFAULT_WINDOWS = ("00:00-06:00", "06:00-12:00", "12:00-18:00", "18:00-24:00")

MISSING_TOKENS = {"", "na", "n/a", "nan", "null", "none", "-", "--", "?"}

TIME_CANDIDATES = ("time", "timestamp", "datetime", "date", "ts", "时刻", "时间")
PRED_CANDIDATES = ("forecast", "pred", "prediction", "predicted", "predicted_power", "预测", "预测值")
ACTUAL_CANDIDATES = ("actual", "observed", "obs", "truth", "actual_power", "真实", "实测", "实测值")
SITE_CANDIDATES = ("site", "station", "plant", "farm", "场站", "站点")
CAPACITY_CANDIDATES = ("capacity", "capacity_mw", "installed_capacity", "cap_mw", "装机容量", "容量")
LEAD_CANDIDATES = ("lead_time", "lead", "leadtime", "horizon", "提前期", "预见期")
TYPE_CANDIDATES = ("forecast_type", "type", "prediction_type", "source", "预测类型")
SPLIT_CANDIDATES = ("split", "set", "dataset", "subset", "role", "数据划分", "划分")

TRAIN_TOKENS = {"train", "training", "训练", "训练集"}
EVAL_TOKENS = {"test", "testing", "valid", "validation", "val", "eval", "holdout", "测试", "测试集", "验证", "验证集"}

FEATURE_LEAK_HINT = re.compile(
    r"(?i)(actual|observed|obs(?:_|$)|truth|ground_?truth|label|target|y_true|residual|"
    r"error|leak|实测|实际|真实|未来|future)"
)
NORM_HINT = re.compile(
    r"(?i)(^|[_\-\s])(norm|normaliz\w*|scaler?|zscore|z_score)([_\-\s]|$)|归一化|标准化|均值|标准差"
)

TIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y%m%d%H%M",
    "%Y%m%d",
)

# 规则表：ID -> (默认严重度, 分类, 标题, 修复建议)
RULES: Dict[str, Tuple[str, str, str, str]] = {
    "TIME_UNPARSEABLE": ("error", "time", "时间戳无法解析", "使用 ISO 时间格式（YYYY-MM-DD HH:MM[:SS] 或 YYYY/MM/DD HH:MM）或指定 --time-col。"),
    "TIME_DUPLICATE": ("warn", "time", "同一站点存在重复时间戳", "排查重复采集/拼接/复制；重复时间点会让按日/时段聚合与持续基线失真。"),
    "TIME_OUT_OF_ORDER": ("warn", "time", "同一站点时间戳乱序", "按时间升序重排输入；持续基线依赖时间顺序。"),
    "SPLIT_TIME_OVERLAP": ("error", "leakage", "训练集与测试/验证集时间区间重叠", "按时间切分训练/验证/测试集，确保评估集时间戳严格晚于训练集且无交集。"),
    "SPLIT_UNKNOWN_VALUES": ("info", "leakage", "split 列存在未识别取值", "split 列建议使用 train/test/valid（或 训练/测试/验证）等明确取值。"),
    "FEATURE_TARGET_LEAK": ("warn", "leakage", "特征列名疑似含实测/未来信息", "确认该列在预测时刻是否已知；若含实际出力、残差、未来观测或标签，请从特征中移除。"),
    "FEATURE_MATCHES_ACTUAL": ("error", "leakage", "特征列数值与实测值完全一致", "该特征与目标列恒等，极可能是标签/实测值误入特征，请删除该列后重新评测。"),
    "FEATURE_HIGH_CORR_ACTUAL": ("warn", "leakage", "特征与实测值近乎完全相关", "核查该特征是否为目标泄漏或未来信息代理；结合业务时点人工确认。"),
    "NORM_PARAM_CROSS_SPLIT": ("warn", "leakage", "归一化参数跨训练/测试集且恒定", "仅用训练集拟合归一化统计量，再应用到验证/测试集；不要把全量数据统计量写回每行。"),
    "NORM_PARAM_SPLIT_DEPENDENT": ("info", "leakage", "归一化参数随 split 变化", "确认每集统计量仅由训练数据计算；测试集统计量若来自测试集自身会造成泄漏。"),
    "NORM_PARAM_UNVERIFIED": ("info", "leakage", "疑似归一化参数列但缺少 split 信息", "提供 split 列或人工确认归一化统计量只在训练集上拟合。"),
    "CAPACITY_MISSING": ("warn", "metadata", "未提供容量，归一化/准确率/合格率使用回退口径", "用 --capacity-mw 或容量列提供额定容量（MW）；回退口径只用于临时参考。"),
    "CAPACITY_ROW_MISSING": ("info", "metadata", "部分行缺少有效容量", "补齐容量列或统一传 --capacity-mw；缺失行已用回退容量计算。"),
    "LEAD_TIME_MISSING": ("warn", "metadata", "未提供提前期（lead time）", "补充提前期列/--lead-time；不同提前期的预测误差不可直接横向比较，口径缺失会削弱评测结论。"),
    "LEAD_TIME_ROW_MISSING": ("info", "metadata", "部分行缺少提前期取值", "确认提前期口径是否统一（如日前/超短期）。"),
    "FORECAST_TYPE_MISSING": ("info", "metadata", "未提供预测类型", "补充预测类型列（日前/超短期/短中期等）便于分口径解读。"),
    "SITE_MISSING": ("info", "metadata", "未提供站点列", "多场站数据请用 --site-col 指定站点列，本报告按单站点（all）汇总。"),
    "SITE_MISSING_VALUE": ("info", "metadata", "部分行站点为空", "补齐站点列；空站点归入 (missing) 分组。"),
    "FORECAST_IDENTICAL_TO_ACTUAL": ("warn", "leakage", "预测列与实测列完全相同", "若这是“完美预测”自测可忽略；否则疑似把实测值当作预测值或发生列错位。"),
    "VALUE_MISSING_OR_INVALID": ("warn", "data", "预测/实测存在缺失或非数值", "缺失或非数值样点已从指标计算中剔除，请修复数据源或确认缺失机制。"),
    "VALUE_NEGATIVE": ("warn", "data", "出力出现负值", "确认电站是否具备负出力能力（如储能/厂用电），否则检查符号或单位。"),
    "VALUE_EXCEEDS_CAPACITY": ("warn", "data", "出力超过容量", "检查容量口径（交流/直流侧、MW）、单位或数据归属。"),
    "CSV_DUPLICATE_HEADER": ("warn", "data", "表头存在重复列名", "重命名重复列，避免列映射歧义（当前取首次出现的列）。"),
}


class InputError(Exception):
    """参数或输入文件错误（退出码 2）。"""


def enable_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


class FindingCollector:
    def __init__(self) -> None:
        self.findings: List[Dict[str, Any]] = []

    def add(
        self,
        rule_id: str,
        message: Optional[str] = None,
        suggestion: Optional[str] = None,
        rows: Optional[Sequence[int]] = None,
        column: Optional[str] = None,
        site: Optional[str] = None,
        detail: Optional[Dict[str, Any]] = None,
        severity: Optional[str] = None,
    ) -> None:
        sev, category, title, default_sug = RULES[rule_id]
        row_list = list(rows or [])
        location: Dict[str, Any] = {}
        if row_list:
            location["rows"] = row_list[:30]
            location["row_count"] = len(row_list)
            location["rows_truncated"] = len(row_list) > 30
        if column:
            location["column"] = column
        if site is not None:
            location["site"] = site
        finding: Dict[str, Any] = {
            "rule_id": rule_id,
            "severity": severity or sev,
            "category": category,
            "title": title,
            "location": location,
            "message": message or title,
            "suggestion": suggestion or default_sug,
            "heuristic": True,
        }
        if detail:
            finding["detail"] = detail
        self.findings.append(finding)

    def counts(self) -> Dict[str, int]:
        out = {"error": 0, "warn": 0, "info": 0}
        for f in self.findings:
            out[f["severity"]] = out.get(f["severity"], 0) + 1
        return out

    def max_severity(self) -> int:
        if not self.findings:
            return 0
        return max(SEVERITY_RANK.get(f["severity"], 0) for f in self.findings)


def parse_numeric(raw: Optional[str]) -> Tuple[str, Optional[float]]:
    """返回 (status, value)，status in {'ok','missing','invalid'}。"""
    if raw is None:
        return "missing", None
    s = raw.strip()
    if s.lower() in MISSING_TOKENS:
        return "missing", None
    try:
        v = float(s)
    except ValueError:
        return "invalid", None
    if not math.isfinite(v):
        return "invalid", None
    return "ok", v


def parse_time_value(raw: Optional[str]) -> Optional[datetime]:
    if raw is None:
        return None
    s = raw.strip()
    if not s or s.lower() in MISSING_TOKENS:
        return None
    iso = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
    try:
        dt = datetime.fromisoformat(iso)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        pass
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def read_csv_rows(path: Path) -> Tuple[List[str], List[List[str]]]:
    if not path.exists():
        raise InputError(f"输入文件不存在: {path.name}")
    if not path.is_file():
        raise InputError(f"输入路径不是文件: {path.name}")
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise InputError(f"无法读取输入文件 {path.name}: {exc}") from exc
    if not raw.strip():
        raise InputError("CSV 为空文件")
    text: Optional[str] = None
    for enc in ("utf-8-sig", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise InputError("CSV 编码无法识别（支持 UTF-8 / GB18030）")
    if text.lstrip("\ufeff").strip() == "":
        raise InputError("CSV 为空文件")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    rows: List[List[str]] = []
    try:
        for row in reader:
            if not row or all(cell.strip() == "" for cell in row):
                continue
            rows.append(row)
    except csv.Error as exc:
        raise InputError(f"CSV 格式错误: {exc}") from exc
    if not rows:
        raise InputError("CSV 为空文件")
    header = [cell.strip() for cell in rows[0]]
    if not header or all(h == "" for h in header):
        raise InputError("CSV 缺少表头")
    data_rows = rows[1:]
    if not data_rows:
        raise InputError("CSV 只有表头、没有数据行")
    width = len(header)
    for i, row in enumerate(data_rows, start=1):
        if len(row) != width:
            raise InputError(f"CSV 第 {i} 条数据行字段数 {len(row)} 与表头列数 {width} 不一致")
    return header, data_rows


def find_col(header: Sequence[str], name: str) -> Optional[int]:
    for i, h in enumerate(header):
        if h == name:
            return i
    low = name.lower()
    for i, h in enumerate(header):
        if h.lower() == low:
            return i
    return None


def autodetect(header: Sequence[str], candidates: Sequence[str]) -> Optional[int]:
    for cand in candidates:
        idx = find_col(header, cand)
        if idx is not None:
            return idx
    return None


def resolve_column(
    header: Sequence[str],
    explicit: Optional[str],
    candidates: Sequence[str],
    label: str,
    required: bool,
) -> Optional[int]:
    if explicit is not None:
        idx = find_col(header, explicit)
        if idx is None:
            raise InputError(f"--{label}-col 指定的列 '{explicit}' 不在表头中；现有列: {', '.join(header)}")
        return idx
    idx = autodetect(header, candidates)
    if idx is None and required:
        raise InputError(f"未找到{label}列；现有列: {', '.join(header)}；请用 --{label}-col 显式指定")
    return idx


def parse_thresholds(raw: str) -> List[float]:
    items = [s.strip() for s in raw.split(",") if s.strip()]
    if not items:
        raise InputError("--accuracy-thresholds 不能为空")
    values: List[float] = []
    for item in items:
        try:
            v = float(item)
        except ValueError as exc:
            raise InputError(f"--accuracy-thresholds 含非法数值: {item}") from exc
        if not math.isfinite(v) or v <= 0 or v > 1:
            raise InputError(f"--accuracy-thresholds 取值应为 (0, 1] 的比例: {item}")
        values.append(v)
    return values


def parse_hhmm(text: str) -> int:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text.strip())
    if not m:
        raise InputError(f"时段格式应为 HH:MM，收到: {text}")
    hh, mm = int(m.group(1)), int(m.group(2))
    if hh == 24 and mm == 0:
        return 24 * 60
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise InputError(f"时段取值越界: {text}")
    return hh * 60 + mm


def parse_windows(raw: str) -> List[Tuple[str, int, int]]:
    items = [s.strip() for s in raw.split(",") if s.strip()]
    if not items:
        raise InputError("--window 不能为空")
    windows: List[Tuple[str, int, int]] = []
    for item in items:
        if "-" not in item:
            raise InputError(f"--window 项应为 HH:MM-HH:MM，收到: {item}")
        start_s, end_s = item.split("-", 1)
        start = parse_hhmm(start_s)
        end = parse_hhmm(end_s)
        if start >= end:
            raise InputError(f"--window 起点必须早于终点: {item}")
        label = f"{start_s.strip().zfill(5)}-{end_s.strip().zfill(5)}"
        windows.append((label, start, end))
    return windows


def pearson(xs: Sequence[float], ys: Sequence[float]) -> Optional[float]:
    n = len(xs)
    if n < 2:
        return None
    mx = math.fsum(xs) / n
    my = math.fsum(ys) / n
    sxx = math.fsum((x - mx) ** 2 for x in xs)
    syy = math.fsum((y - my) ** 2 for y in ys)
    if sxx <= 0 or syy <= 0:
        return None
    sxy = math.fsum((x - mx) * (y - my) for x, y in zip(xs, ys))
    r = sxy / math.sqrt(sxx * syy)
    return max(-1.0, min(1.0, r))


def dir_class(delta: float, band: float) -> str:
    if delta > band:
        return "up"
    if delta < -band:
        return "down"
    return "flat"


def compute_metrics(
    rows: Sequence[Dict[str, Any]],
    thresholds: Sequence[float],
    mape_zero_eps: float,
    direction: bool,
    deadband_frac: float,
) -> Dict[str, Any]:
    n = len(rows)
    base: Dict[str, Any] = {
        "n": n,
        "mae": None,
        "rmse": None,
        "nrmse": None,
        "nrmse_pct": None,
        "accuracy": None,
        "accuracy_pct": None,
        "bias": None,
        "bias_pct_cap": None,
        "mape": None,
        "mape_valid_n": 0,
        "mape_zero_n": 0,
        "correlation": None,
        "capacity_mw": None,
        "qualified_rates": {f"{t:g}": None for t in thresholds},
        "qualified_rates_pct": {f"{t:g}": None for t in thresholds},
        "persistence": {
            "n_pairs": 0,
            "mae": None,
            "rmse": None,
            "mse": None,
            "rmse_forecast": None,
            "mse_forecast": None,
            "rmse_skill_score": None,
            "skill_score": None,
        },
    }
    if n == 0:
        if direction:
            base["directional"] = None
        return base
    errs = [r["forecast"] - r["actual"] for r in rows]
    abs_errs = [abs(e) for e in errs]
    mae = math.fsum(abs_errs) / n
    mse = math.fsum(e * e for e in errs) / n
    rmse = math.sqrt(mse)
    bias = math.fsum(errs) / n
    caps = [r["cap"] for r in rows if r.get("cap") is not None and r["cap"] > 0]
    group_cap = (math.fsum(caps) / len(caps)) if caps else None
    base["mae"] = mae
    base["rmse"] = rmse
    base["bias"] = bias
    base["capacity_mw"] = group_cap
    if group_cap:
        nrmse = rmse / group_cap
        base["nrmse"] = nrmse
        base["nrmse_pct"] = 100.0 * nrmse
        base["accuracy"] = 1.0 - nrmse
        base["accuracy_pct"] = 100.0 * (1.0 - nrmse)
        base["bias_pct_cap"] = 100.0 * bias / group_cap
        for t in thresholds:
            key = f"{t:g}"
            hits = 0
            valid = 0
            for r, ae in zip(rows, abs_errs):
                cap = r.get("cap")
                if cap is None or cap <= 0:
                    continue
                valid += 1
                if ae <= t * cap + 1e-12:
                    hits += 1
            if valid > 0:
                rate = hits / valid
                base["qualified_rates"][key] = rate
                base["qualified_rates_pct"][key] = 100.0 * rate
    mape_valid = 0
    mape_zero = 0
    mape_sum = 0.0
    for r, ae in zip(rows, abs_errs):
        if abs(r["actual"]) <= mape_zero_eps:
            mape_zero += 1
            continue
        mape_valid += 1
        mape_sum += ae / abs(r["actual"])
    base["mape_valid_n"] = mape_valid
    base["mape_zero_n"] = mape_zero
    base["mape"] = (100.0 * mape_sum / mape_valid) if mape_valid > 0 else None
    base["correlation"] = pearson([r["forecast"] for r in rows], [r["actual"] for r in rows])

    pairs = [r for r in rows if r.get("persist") is not None]
    p = base["persistence"]
    p["n_pairs"] = len(pairs)
    if pairs:
        p_errs = [r["persist"] - r["actual"] for r in pairs]
        p_mse = math.fsum(e * e for e in p_errs) / len(pairs)
        p_rmse = math.sqrt(p_mse)
        p_mae = math.fsum(abs(e) for e in p_errs) / len(pairs)
        p["mae"] = p_mae
        p["rmse"] = p_rmse
        p["mse"] = p_mse
        p["rmse_forecast"] = None
        p["mse_forecast"] = None
        # 模型在配对子集上的误差（与持续基线同一样本集，保证可比）
        f_errs = [r["forecast"] - r["actual"] for r in pairs]
        f_mse = math.fsum(e * e for e in f_errs) / len(pairs)
        f_rmse = math.sqrt(f_mse)
        p["mse_forecast"] = f_mse
        p["rmse_forecast"] = f_rmse
        if p_mse > 0:
            p["skill_score"] = 1.0 - f_mse / p_mse
        if p_rmse > 0:
            p["rmse_skill_score"] = 1.0 - f_rmse / p_rmse

    if direction:
        classes = ("up", "flat", "down")
        confusion = {a: {c: 0 for c in classes} for a in classes}
        correct = 0
        for r in pairs:
            cap = r.get("cap") or 0.0
            band = abs(deadband_frac) * cap
            prev = r["persist"]
            actual_cls = dir_class(r["actual"] - prev, band)
            pred_cls = dir_class(r["forecast"] - prev, band)
            confusion[actual_cls][pred_cls] += 1
            if actual_cls == pred_cls:
                correct += 1
        base["directional"] = {
            "n_pairs": len(pairs),
            "deadband_frac": deadband_frac,
            "accuracy": (correct / len(pairs)) if pairs else None,
            "confusion": confusion,
        }
    return base


def fmt_num(value: Optional[float], digits: int = 4) -> str:
    if value is None:
        return "—"
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return "—"
    return f"{value:.{digits}f}"


def fmt_pct(value: Optional[float], digits: int = 2) -> str:
    if value is None:
        return "—"
    return f"{value:.{digits}f}%"


def classify_split(value: str) -> str:
    v = value.strip().lower()
    if not v:
        return ""
    if v in TRAIN_TOKENS:
        return "train"
    if v in EVAL_TOKENS:
        return "eval"
    return "unknown"


def leakage_and_quality_checks(
    records: Sequence[Dict[str, Any]],
    metrics_rows: Sequence[Dict[str, Any]],
    header: Sequence[str],
    feature_indices: Sequence[int],
    norm_indices: Sequence[int],
    split_col_present: bool,
    lead_present: bool,
    type_col_present: bool,
    site_col_present: bool,
    capacity_missing: bool,
    capacity_partial_rows: int,
    finder: FindingCollector,
) -> None:
    # 时间检查（按站点，保持文件顺序判断乱序）
    by_site_time: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in records:
        if r["time"] is not None:
            by_site_time[r["site_key"]].append(r)
    dup_rows: List[int] = []
    dup_groups: List[Dict[str, Any]] = []
    ooo_rows: List[int] = []
    for site_key, rows in by_site_time.items():
        counts = Counter(r["time"] for r in rows)
        for t, c in counts.items():
            if c > 1:
                idxs = [r["idx"] for r in rows if r["time"] == t]
                dup_rows.extend(idxs)
                dup_groups.append({"site": site_key, "time": t.strftime("%Y-%m-%d %H:%M:%S"), "rows": idxs})
        prev: Optional[Dict[str, Any]] = None
        for r in rows:
            if prev is not None and r["time"] < prev["time"]:
                ooo_rows.append(r["idx"])
            prev = r
    if dup_rows:
        finder.add(
            "TIME_DUPLICATE",
            message=f"检测到 {len(dup_groups)} 组重复时间戳（共 {len(dup_rows)} 行）",
            rows=sorted(set(dup_rows)),
            detail={"groups": dup_groups[:10]},
        )
    if ooo_rows:
        finder.add(
            "TIME_OUT_OF_ORDER",
            message=f"同一站点内有 {len(ooo_rows)} 行时间戳早于前一行",
            rows=sorted(set(ooo_rows)),
        )

    # split 交叉检查
    split_records = [r for r in records if r["split_class"] in ("train", "eval") and r["time"] is not None]
    if split_col_present:
        unknown = sorted({r["split_raw"] for r in records if r["split_class"] == "unknown" and r["split_raw"]})
        if unknown:
            finder.add(
                "SPLIT_UNKNOWN_VALUES",
                message=f"split 列存在未识别取值: {', '.join(unknown[:10])}",
                column=header[r["split_idx"]] if records and records[0].get("split_idx") is not None else None,
            )
        overlap_rows: List[int] = []
        details: List[Dict[str, Any]] = []
        for site_key in sorted({r["site_key"] for r in split_records}):
            train = [r for r in split_records if r["site_key"] == site_key and r["split_class"] == "train"]
            ev = [r for r in split_records if r["site_key"] == site_key and r["split_class"] == "eval"]
            if not train or not ev:
                continue
            t_min = min(r["time"] for r in train)
            t_max = max(r["time"] for r in train)
            e_min = min(r["time"] for r in ev)
            e_max = max(r["time"] for r in ev)
            if max(t_min, e_min) <= min(t_max, e_max):
                train_ts = {r["time"] for r in train}
                ev_ts = {r["time"] for r in ev}
                exact = train_ts & ev_ts
                for r in train + ev:
                    if r["time"] in exact or (e_min <= r["time"] <= e_max and r["split_class"] == "train") or (t_min <= r["time"] <= t_max and r["split_class"] == "eval"):
                        overlap_rows.append(r["idx"])
                details.append(
                    {
                        "site": site_key,
                        "train_range": [t_min.strftime("%Y-%m-%d %H:%M:%S"), t_max.strftime("%Y-%m-%d %H:%M:%S")],
                        "eval_range": [e_min.strftime("%Y-%m-%d %H:%M:%S"), e_max.strftime("%Y-%m-%d %H:%M:%S")],
                        "exact_duplicate_times": len(exact),
                    }
                )
        if details:
            finder.add(
                "SPLIT_TIME_OVERLAP",
                message=f"训练集与测试/验证集时间区间重叠（{len(details)} 个站点）",
                rows=sorted(set(overlap_rows)),
                detail={"sites": details[:10]},
            )

    # 特征泄漏检查（名称 / 数值恒等 / 高相关）
    for ci in feature_indices:
        cname = header[ci]
        if FEATURE_LEAK_HINT.search(cname):
            finder.add(
                "FEATURE_TARGET_LEAK",
                message=f"特征列 '{cname}' 名称疑似含实测/标签/未来信息",
                column=cname,
            )
        xs: List[float] = []
        ys: List[float] = []
        match_rows: List[int] = []
        numeric_rows = 0
        for r in metrics_rows:
            status, v = parse_numeric(r["raw"][ci] if ci < len(r["raw"]) else None)
            if status != "ok" or v is None:
                continue
            numeric_rows += 1
            xs.append(v)
            ys.append(r["actual"])
            if abs(v - r["actual"]) <= 1e-9 * max(1.0, abs(r["actual"])):
                match_rows.append(r["idx"])
        if numeric_rows >= 3 and len(match_rows) == numeric_rows:
            finder.add(
                "FEATURE_MATCHES_ACTUAL",
                message=f"特征列 '{cname}' 在全部 {numeric_rows} 个有效样点与实测值完全一致",
                rows=match_rows,
                column=cname,
            )
        elif numeric_rows >= 5:
            r_corr = pearson(xs, ys)
            if r_corr is not None and abs(r_corr) >= 0.999:
                finder.add(
                    "FEATURE_HIGH_CORR_ACTUAL",
                    message=f"特征列 '{cname}' 与实测值相关系数 {r_corr:.4f}（|r| ≥ 0.999）",
                    column=cname,
                    detail={"correlation": r_corr, "n": numeric_rows},
                )

    # 归一化参数是否跨集
    if norm_indices:
        for ci in norm_indices:
            cname = header[ci]
            values: List[float] = []
            split_vals: Dict[str, List[float]] = defaultdict(list)
            for r in records:
                status, v = parse_numeric(r["raw"][ci] if ci < len(r["raw"]) else None)
                if status != "ok" or v is None:
                    continue
                values.append(v)
                if r["split_class"] in ("train", "eval"):
                    split_vals[r["split_class"]].append(v)
            if not values:
                continue
            if split_vals.get("train") and split_vals.get("eval"):
                all_same = max(values) - min(values) <= 1e-9 * max(1.0, abs(values[0]))
                if all_same:
                    finder.add(
                        "NORM_PARAM_CROSS_SPLIT",
                        message=f"归一化参数列 '{cname}' 在训练/测试集上取值恒定为 {values[0]:g}，疑似用全量数据拟合后跨集复用",
                        column=cname,
                        detail={"constant_value": values[0]},
                    )
                else:
                    finder.add(
                        "NORM_PARAM_SPLIT_DEPENDENT",
                        message=f"归一化参数列 '{cname}' 在不同 split 上取值不同，需确认仅由训练集拟合",
                        column=cname,
                    )
            else:
                finder.add(
                    "NORM_PARAM_UNVERIFIED",
                    message=f"检测到疑似归一化参数列 '{cname}'，但缺少 split 信息，无法判断是否跨集拟合",
                    column=cname,
                )

    # 口径信息缺失
    if capacity_missing:
        finder.add(
            "CAPACITY_MISSING",
            message="未提供容量（--capacity-mw 或容量列），nRMSE/准确率/合格率回退使用 max(actual) 作为容量，bias% 同理",
        )
    if capacity_partial_rows > 0:
        finder.add(
            "CAPACITY_ROW_MISSING",
            message=f"有 {capacity_partial_rows} 行缺少有效容量，已用回退容量计算",
            rows=[r["idx"] for r in metrics_rows if r.get("cap_source") == "fallback_default"],
        )
    if not lead_present:
        finder.add("LEAD_TIME_MISSING", message="未提供提前期列或 --lead-time，无法区分日前/超短期等口径")
    if not type_col_present:
        finder.add("FORECAST_TYPE_MISSING", message="未提供预测类型列（如日前/超短期）")
    if not site_col_present:
        finder.add("SITE_MISSING", message="未提供站点列，按单站点（all）汇总")
    else:
        missing_site = [r["idx"] for r in records if not r["site_raw"].strip()]
        if missing_site:
            finder.add(
                "SITE_MISSING_VALUE",
                message=f"有 {len(missing_site)} 行站点为空，已归入 (missing)",
                rows=missing_site,
            )

    # 预测与实测完全相同
    if len(metrics_rows) >= 3:
        scale = max(1.0, max(abs(r["actual"]) for r in metrics_rows))
        same = [r for r in metrics_rows if abs(r["forecast"] - r["actual"]) <= 1e-9 * scale]
        if len(same) == len(metrics_rows):
            finder.add(
                "FORECAST_IDENTICAL_TO_ACTUAL",
                message=f"全部 {len(metrics_rows)} 个样点的预测值与实测值相同",
                rows=[r["idx"] for r in metrics_rows],
            )

    # 数值范围
    neg_rows = [r["idx"] for r in metrics_rows if r["forecast"] < -1e-9 or r["actual"] < -1e-9]
    if neg_rows:
        finder.add("VALUE_NEGATIVE", message=f"有 {len(neg_rows)} 行出力为负值", rows=neg_rows)
    over_rows: List[int] = []
    for r in metrics_rows:
        cap = r.get("cap")
        if cap is None or cap <= 0:
            continue
        if max(r["forecast"], r["actual"]) > cap * 1.001 + 1e-9:
            over_rows.append(r["idx"])
    if over_rows:
        finder.add("VALUE_EXCEEDS_CAPACITY", message=f"有 {len(over_rows)} 行出力超过容量", rows=over_rows)


def build_report(args: argparse.Namespace) -> Dict[str, Any]:
    path = Path(args.input)
    header, data_rows = read_csv_rows(path)

    finder = FindingCollector()

    # 重复表头提醒
    dup_headers = [name for name, c in Counter(h.lower() for h in header if h).items() if c > 1]
    if dup_headers:
        finder.add(
            "CSV_DUPLICATE_HEADER",
            message=f"表头存在重复列名: {', '.join(dup_headers[:10])}",
            detail={"duplicates": dup_headers},
        )

    time_idx = resolve_column(header, args.time_col, TIME_CANDIDATES, "time", True)
    pred_idx = resolve_column(header, args.pred_col, PRED_CANDIDATES, "pred", True)
    actual_idx = resolve_column(header, args.actual_col, ACTUAL_CANDIDATES, "actual", True)
    assert time_idx is not None and pred_idx is not None and actual_idx is not None
    if pred_idx == actual_idx:
        raise InputError("预测列与实测列不能是同一列")
    site_idx = resolve_column(header, args.site_col, SITE_CANDIDATES, "site", False)
    cap_idx = resolve_column(header, None, CAPACITY_CANDIDATES, "capacity", False)
    lead_idx = resolve_column(header, None, LEAD_CANDIDATES, "lead-time", False)
    type_idx = resolve_column(header, None, TYPE_CANDIDATES, "forecast-type", False)
    split_idx = resolve_column(header, None, SPLIT_CANDIDATES, "split", False)

    # 特征列与归一化参数列
    role_indices = {i for i in (time_idx, pred_idx, actual_idx, site_idx, cap_idx, lead_idx, type_idx, split_idx) if i is not None}
    if args.feature_cols:
        feature_indices: List[int] = []
        for name in [s.strip() for s in args.feature_cols.split(",") if s.strip()]:
            idx = find_col(header, name)
            if idx is None:
                raise InputError(f"--feature-cols 指定的列 '{name}' 不在表头中")
            if idx not in feature_indices:
                feature_indices.append(idx)
    else:
        feature_indices = [i for i in range(len(header)) if i not in role_indices and header[i] != ""]
    if args.norm_cols:
        norm_indices: List[int] = []
        for name in [s.strip() for s in args.norm_cols.split(",") if s.strip()]:
            idx = find_col(header, name)
            if idx is None:
                raise InputError(f"--norm-cols 指定的列 '{name}' 不在表头中")
            if idx not in norm_indices:
                norm_indices.append(idx)
    else:
        norm_indices = [i for i in feature_indices if NORM_HINT.search(header[i])]

    thresholds = parse_thresholds(args.accuracy_thresholds)
    windows = parse_windows(args.window)
    if args.capacity_mw is not None and args.capacity_mw <= 0:
        raise InputError("--capacity-mw 必须大于 0")
    if args.lead_time is not None and args.lead_time < 0:
        raise InputError("--lead-time 不能为负")
    if args.direction_deadband < 0:
        raise InputError("--direction-deadband 不能为负")
    if args.mape_zero_eps < 0:
        raise InputError("--mape-zero-eps 不能为负")

    # 解析记录
    records: List[Dict[str, Any]] = []
    invalid_value_rows: List[int] = []
    unparseable_time_rows: List[int] = []
    for i, row in enumerate(data_rows, start=1):
        t_raw = row[time_idx]
        t_val = parse_time_value(t_raw)
        if t_val is None:
            unparseable_time_rows.append(i)
        f_status, f_val = parse_numeric(row[pred_idx])
        a_status, a_val = parse_numeric(row[actual_idx])
        if f_status != "ok" or a_status != "ok":
            invalid_value_rows.append(i)
        site_raw = row[site_idx] if site_idx is not None else ""
        site_key = site_raw.strip() if site_raw.strip() else "(missing)"
        split_raw = row[split_idx].strip() if split_idx is not None else ""
        records.append(
            {
                "idx": i,
                "raw": row,
                "time": t_val,
                "time_raw": t_raw,
                "forecast": f_val if f_status == "ok" else None,
                "actual": a_val if a_status == "ok" else None,
                "site_raw": site_raw,
                "site_key": site_key if site_idx is not None else "all",
                "split_raw": split_raw,
                "split_class": classify_split(split_raw) if split_idx is not None else "",
                "split_idx": split_idx,
                "cap_raw": row[cap_idx] if cap_idx is not None else None,
                "lead_raw": row[lead_idx] if lead_idx is not None else None,
                "type_raw": row[type_idx] if type_idx is not None else None,
                "cap": None,
                "cap_source": None,
                "persist": None,
            }
        )

    if unparseable_time_rows:
        finder.add(
            "TIME_UNPARSEABLE",
            message=f"有 {len(unparseable_time_rows)} 行时间戳无法解析（无法参与按日/时段分组）",
            rows=unparseable_time_rows,
        )
    if invalid_value_rows:
        finder.add(
            "VALUE_MISSING_OR_INVALID",
            message=f"有 {len(invalid_value_rows)} 行预测或实测缺失/非数值，已从指标计算中剔除",
            rows=invalid_value_rows,
        )

    base_rows = [r for r in records if r["time"] is not None and r["forecast"] is not None and r["actual"] is not None]
    if not base_rows:
        raise InputError("没有同时具备有效时间、预测值、实测值的样点，无法评测")

    # 容量解析
    max_actual = max(abs(r["actual"]) for r in base_rows)
    default_cap: Optional[float] = None
    capacity_source = "none"
    capacity_missing = False
    capacity_partial_rows = 0
    if args.capacity_mw is not None:
        default_cap = float(args.capacity_mw)
        capacity_source = "cli"
        for r in base_rows:
            r["cap"] = default_cap
            r["cap_source"] = "cli"
    else:
        for r in base_rows:
            if cap_idx is not None:
                status, v = parse_numeric(r["cap_raw"])
                if status == "ok" and v is not None and v > 0:
                    r["cap"] = v
                    r["cap_source"] = "column"
        has_col_cap = any(r["cap"] is not None for r in base_rows)
        if has_col_cap:
            capacity_source = "column"
            missing_cap_rows = [r for r in base_rows if r["cap"] is None]
            capacity_partial_rows = len(missing_cap_rows)
            if missing_cap_rows and max_actual > 0:
                for r in missing_cap_rows:
                    r["cap"] = max_actual
                    r["cap_source"] = "fallback_default"
        else:
            capacity_missing = True
            if max_actual > 0:
                default_cap = max_actual
                capacity_source = "fallback_max_actual"
                for r in base_rows:
                    r["cap"] = default_cap
                    r["cap_source"] = "fallback_max_actual"
            else:
                capacity_source = "none"

    # 持续基线：按站点时间升序，前一天/上一时点的实际值
    by_site_sorted: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in records:
        if r["time"] is not None and r["actual"] is not None:
            by_site_sorted[r["site_key"]].append(r)
    for rows in by_site_sorted.values():
        rows.sort(key=lambda r: (r["time"], r["idx"]))
        prev_actual: Optional[float] = None
        for r in rows:
            r["persist"] = prev_actual
            prev_actual = r["actual"]

    # 泄漏与质量启发式检查
    lead_present = (args.lead_time is not None) or (
        lead_idx is not None and any((r["lead_raw"] or "").strip().lower() not in MISSING_TOKENS for r in records)
    )
    type_col_present = type_idx is not None and any((r["type_raw"] or "").strip() != "" for r in records)
    leakage_and_quality_checks(
        records=records,
        metrics_rows=base_rows,
        header=header,
        feature_indices=feature_indices,
        norm_indices=norm_indices,
        split_col_present=split_idx is not None,
        lead_present=lead_present,
        type_col_present=type_col_present,
        site_col_present=site_idx is not None,
        capacity_missing=capacity_missing,
        capacity_partial_rows=capacity_partial_rows,
        finder=finder,
    )
    if lead_idx is not None and lead_present:
        missing_lead = [r["idx"] for r in records if (r["lead_raw"] or "").strip().lower() in MISSING_TOKENS]
        if missing_lead:
            finder.add("LEAD_TIME_ROW_MISSING", message=f"有 {len(missing_lead)} 行提前期为空", rows=missing_lead)

    # 分组与指标
    def metrics_for(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        return compute_metrics(rows, thresholds, args.mape_zero_eps, args.direction, args.direction_deadband)

    overall = metrics_for(base_rows)

    by_site: Dict[str, Dict[str, Any]] = {}
    site_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in base_rows:
        site_groups[r["site_key"]].append(r)
    for key in sorted(site_groups):
        by_site[key] = metrics_for(site_groups[key])

    by_day: Dict[str, Dict[str, Any]] = {}
    day_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in base_rows:
        day_groups[r["time"].strftime("%Y-%m-%d")].append(r)
    for key in sorted(day_groups):
        by_day[key] = metrics_for(day_groups[key])

    by_window: Dict[str, Dict[str, Any]] = {}
    win_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    outside_rows: List[Dict[str, Any]] = []
    for r in base_rows:
        t = r["time"]
        minute = t.hour * 60 + t.minute + t.second / 60.0
        matched = False
        for label, start, end in windows:
            if start <= minute < end:
                win_groups[label].append(r)
                matched = True
                break
        if not matched:
            outside_rows.append(r)
    for label, _start, _end in windows:
        if win_groups.get(label):
            by_window[label] = metrics_for(win_groups[label])
    if outside_rows:
        by_window["outside"] = metrics_for(outside_rows)

    counts = finder.counts()
    if counts["error"] > 0:
        verdict, verdict_cn = "fail", "存在 error 级问题（可能含数据泄漏或输入口径错误）"
    elif counts["warn"] > 0 or counts["info"] > 0:
        verdict, verdict_cn = "attention", "存在提示项，请人工确认"
    else:
        verdict, verdict_cn = "pass", "未命中任何启发式问题"

    by_rule: Dict[str, int] = {}
    for f in finder.findings:
        by_rule[f["rule_id"]] = by_rule.get(f["rule_id"], 0) + 1

    report = {
        "schema": SCHEMA_NAME,
        "schema_version": SCHEMA_VERSION,
        "tool": {"name": TOOL_NAME, "version": TOOL_VERSION},
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "parameters": {
            "input": path.name,
            "columns": {
                "time": header[time_idx],
                "forecast": header[pred_idx],
                "actual": header[actual_idx],
                "site": header[site_idx] if site_idx is not None else None,
                "capacity": header[cap_idx] if cap_idx is not None else None,
                "lead_time": header[lead_idx] if lead_idx is not None else None,
                "forecast_type": header[type_idx] if type_idx is not None else None,
                "split": header[split_idx] if split_idx is not None else None,
                "features": [header[i] for i in feature_indices],
                "norm_params": [header[i] for i in norm_indices],
            },
            "capacity_mw": args.capacity_mw,
            "capacity_source": capacity_source,
            "capacity_fallback_mw": default_cap if capacity_source in ("fallback_max_actual", "none") else None,
            "accuracy_thresholds": thresholds,
            "windows": [label for label, _s, _e in windows],
            "mape_zero_eps": args.mape_zero_eps,
            "direction": bool(args.direction),
            "direction_deadband": args.direction_deadband,
            "lead_time": args.lead_time,
            "fail_on": args.fail_on,
        },
        "summary": {
            "n_rows_total": len(data_rows),
            "n_rows_evaluated": len(base_rows),
            "n_rows_skipped": len(data_rows) - len(base_rows),
            "n_sites": len(by_site),
            "n_days": len(by_day),
            "n_windows": len([k for k in by_window if k != "outside"]),
            "capacity_mw": overall["capacity_mw"],
            "capacity_source": capacity_source,
            "severity_counts": counts,
            "findings_total": len(finder.findings),
            "max_severity": max((SEVERITY_RANK[f["severity"]] for f in finder.findings), default=0),
            "verdict": verdict,
            "verdict_cn": verdict_cn,
        },
        "overall": overall,
        "by_site": by_site,
        "by_day": by_day,
        "by_time_window": by_window,
        "findings": finder.findings,
        "by_rule": by_rule,
        "disclaimer": "所有泄漏与质量检查均为启发式初筛，不是对数据或模型的判决；指标口径须结合当地电网/合同/标准确认。",
    }
    return report


def md_location(loc: Dict[str, Any]) -> str:
    parts: List[str] = []
    if loc.get("site"):
        parts.append(f"site={loc['site']}")
    if loc.get("column"):
        parts.append(f"col={loc['column']}")
    if loc.get("rows"):
        rows = loc["rows"]
        text = ",".join(str(x) for x in rows[:6])
        if len(rows) > 6:
            text += ",…"
        if loc.get("rows_truncated") or loc.get("row_count", len(rows)) > len(rows):
            text += f" (共{loc.get('row_count', len(rows))}行)"
        parts.append(f"rows={text}")
    return "; ".join(parts) if parts else "—"


def md_metrics_table(rows: Sequence[Tuple[str, Dict[str, Any]]], thresholds: Sequence[float], direction: bool) -> List[str]:
    lines: List[str] = []
    head = "| 分组 | n | MAE | RMSE | nRMSE | 准确率 | Bias | Bias%Cap | MAPE | 相关系数 |"
    sep = "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
    lines.append(head)
    lines.append(sep)
    for key, m in rows:
        lines.append(
            "| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
                key,
                m["n"],
                fmt_num(m["mae"]),
                fmt_num(m["rmse"]),
                fmt_pct(m["nrmse_pct"]),
                fmt_pct(m["accuracy_pct"]),
                fmt_num(m["bias"]),
                fmt_pct(m["bias_pct_cap"]),
                fmt_pct(m["mape"]),
                fmt_num(m["correlation"], 4),
            )
        )
    lines.append("")
    th_keys = [f"{t:g}" for t in thresholds]
    lines.append("合格率（|forecast-actual| ≤ 阈值×容量 的样点占比）：")
    lines.append("")
    lines.append("| 分组 | " + " | ".join(f"≤{k}×Cap" for k in th_keys) + " |")
    lines.append("|---|" + "|".join(["---:"] * len(th_keys)) + "|")
    for key, m in rows:
        vals = [fmt_pct(m["qualified_rates_pct"].get(k)) for k in th_keys]
        lines.append("| " + key + " | " + " | ".join(vals) + " |")
    lines.append("")
    lines.append("持续预测基线对比（1-step persistence = 同站点上一时点实测）：")
    lines.append("")
    lines.append("| 分组 | 配对数 | 持续RMSE | 模型RMSE(配对) | skill_score(1-MSE/ MSE_p) | RMSE skill |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for key, m in rows:
        p = m["persistence"]
        lines.append(
            "| {} | {} | {} | {} | {} | {} |".format(
                key,
                p["n_pairs"],
                fmt_num(p["rmse"]),
                fmt_num(p["rmse_forecast"]),
                fmt_num(p["skill_score"]),
                fmt_num(p["rmse_skill_score"]),
            )
        )
    if direction:
        lines.append("")
        lines.append("方向性（可选，预测/实测相对上一时点实际值的变化方向，三类混淆矩阵见 JSON）：")
        lines.append("")
        lines.append("| 分组 | 配对数 | 方向准确率 |")
        lines.append("|---|---:|---:|")
        for key, m in rows:
            d = m.get("directional") or {}
            lines.append(f"| {key} | {d.get('n_pairs', 0)} | {fmt_pct(100.0 * d['accuracy'] if d.get('accuracy') is not None else None)} |")
    return lines


def render_markdown(report: Dict[str, Any]) -> str:
    s = report["summary"]
    p = report["parameters"]
    overall = report["overall"]
    thresholds = p["accuracy_thresholds"]
    direction = p["direction"]
    lines: List[str] = []
    lines.append("# 风光出力预测评测报告")
    lines.append("")
    lines.append(f"- 输入文件：`{p['input']}`")
    lines.append(f"- 评测样点数：{s['n_rows_evaluated']} / {s['n_rows_total']}（跳过 {s['n_rows_skipped']}）")
    lines.append(f"- 容量：{fmt_num(s['capacity_mw'])} MW（来源：`{s['capacity_source']}`）")
    lines.append(f"- 总体结论：**{s['verdict']}** — {s['verdict_cn']}")
    lines.append(f"- 发现项：error {s['severity_counts']['error']} / warn {s['severity_counts']['warn']} / info {s['severity_counts']['info']}")
    lines.append("")
    lines.append("## 指标口径")
    lines.append("")
    lines.append("- MAE = mean(|forecast - actual|)；RMSE = sqrt(mean((forecast - actual)^2))；Bias = mean(forecast - actual)")
    lines.append("- nRMSE = RMSE / 容量；准确率 = 1 - nRMSE（均以百分比展示时 ×100）")
    lines.append("- 合格率 = |forecast - actual| ≤ 阈值×容量 的样点占比；阈值：" + ", ".join(f"{t:g}" for t in thresholds))
    lines.append("- MAPE 仅统计 |actual| > 零值保护阈值（{}）的样点；实际值为零/近零的样点被排除并计数".format(p["mape_zero_eps"]))
    lines.append("- 相关系数为 Pearson r；预测序列方差为 0 时无法定义（显示 —）")
    lines.append("- skill_score = 1 - MSE_model / MSE_persistence（在配对的持续基线样本上计算）")
    lines.append("")
    lines.append("## 整体指标")
    lines.append("")
    lines.extend(md_metrics_table([("overall", overall)], thresholds, direction))
    lines.append("")
    lines.append(f"## 按站点（{s['n_sites']}）")
    lines.append("")
    lines.extend(md_metrics_table(list(report["by_site"].items()), thresholds, direction))
    lines.append("")
    lines.append(f"## 按日（{s['n_days']}）")
    lines.append("")
    lines.extend(md_metrics_table(list(report["by_day"].items()), thresholds, direction))
    lines.append("")
    lines.append(f"## 按时段（{s['n_windows']}）")
    lines.append("")
    lines.extend(md_metrics_table(list(report["by_time_window"].items()), thresholds, direction))
    lines.append("")
    lines.append(f"## 防数据泄漏与口径检查（{s['findings_total']} 条）")
    lines.append("")
    if not report["findings"]:
        lines.append("未命中任何启发式检查项。")
    else:
        lines.append("| 严重度 | 规则ID | 位置 | 说明 | 建议 |")
        lines.append("|---|---|---|---|---|")
        for f in report["findings"]:
            msg = str(f["message"]).replace("|", "\\|")
            sug = str(f["suggestion"]).replace("|", "\\|")
            lines.append(f"| {f['severity']} | `{f['rule_id']}` | {md_location(f.get('location', {}))} | {msg} | {sug} |")
    lines.append("")
    lines.append("> 说明：以上检查均为启发式初筛，可能误报/漏报，需要结合原始数据与业务时点人工确认；指标定义与考核阈值请以当地电网/交易规则/合同为准。")
    lines.append("")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="forecast_eval.py",
        description="风光出力预测评测与防数据泄漏检查（纯 Python 标准库）。输入含 time/forecast/actual（及可选容量、站点、预测类型、提前期、split、特征列）的 CSV。",
    )
    parser.add_argument("input", help="输入 CSV 路径（首行表头）")
    parser.add_argument("--capacity-mw", type=float, default=None, help="额定容量（MW），提供时覆盖容量列")
    parser.add_argument("--time-col", default=None, help="时间列名（默认自动识别 time/timestamp/datetime/date/ts）")
    parser.add_argument("--pred-col", default=None, help="预测出力列名（默认自动识别 forecast/pred/prediction 等）")
    parser.add_argument("--actual-col", default=None, help="实测出力列名（默认自动识别 actual/observed/obs 等）")
    parser.add_argument("--site-col", default=None, help="站点列名（默认自动识别 site/station/plant 等）")
    parser.add_argument("--feature-cols", default=None, help="逗号分隔的特征列名（默认取所有未识别角色的额外列）")
    parser.add_argument("--norm-cols", default=None, help="逗号分隔的归一化参数列名（默认按列名启发式识别）")
    parser.add_argument("--lead-time", type=float, default=None, help="提前期数值（小时等，仅作口径声明；未给且无提前期列时告警）")
    parser.add_argument("--accuracy-thresholds", default=",".join(f"{t:g}" for t in DEFAULT_THRESHOLDS), help="合格率阈值，逗号分隔的容量比例（0,1]，默认 0.05,0.1,0.15,0.2,0.25")
    parser.add_argument("--window", default=",".join(DEFAULT_WINDOWS), help="时段分组定义，逗号分隔的 HH:MM-HH:MM，默认四段 6 小时")
    parser.add_argument("--mape-zero-eps", type=float, default=1e-9, help="MAPE 零值保护阈值：|actual| 不大于该值的样点不参与 MAPE，默认 1e-9")
    parser.add_argument("--direction", action="store_true", help="启用方向性指标与三类混淆矩阵（相对上一时点实际值的变化方向）")
    parser.add_argument("--direction-deadband", type=float, default=0.01, help="方向性 deadband（容量比例），默认 0.01")
    parser.add_argument("--json", action="store_true", help="标准输出打印 JSON 而非 Markdown")
    parser.add_argument("--out-json", default=None, help="写出 JSON 报告路径")
    parser.add_argument("--out-md", default=None, help="写出 Markdown 报告路径")
    parser.add_argument("--quiet", action="store_true", help="不向标准输出打印报告正文（仍写文件与返回退出码）")
    parser.add_argument("--fail-on", choices=FAIL_ON_CHOICES, default="error", help="退出码阈值：存在 >= 该严重度的发现返回 1；never 恒为 0（默认 error）")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    enable_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        report = build_report(args)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    markdown = render_markdown(report)
    json_text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out_json:
        out_path = Path(args.out_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json_text + "\n", encoding="utf-8")
    if args.out_md:
        out_path = Path(args.out_md)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(markdown, encoding="utf-8")
    if not args.quiet:
        if args.json:
            print(json_text)
        else:
            print(markdown)
    if args.fail_on == "never":
        return 0
    threshold = SEVERITY_RANK[args.fail_on]
    max_sev = report["summary"]["max_severity"]
    return 1 if max_sev >= threshold else 0


if __name__ == "__main__":
    sys.exit(main())
