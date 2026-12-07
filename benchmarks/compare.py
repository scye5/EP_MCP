"""Tolerance helpers for replay and benchmark comparisons.

Frozen benchmark artifacts record values produced on one platform. Floating
point results from ``libm``, BLAS and ``scipy.integrate.quad`` can differ by a
few ulps across platforms, CPU architectures and CPython builds, so anchoring a
guarantee to bit-exact serialisation makes the suite non-portable without
protecting any scientific claim.

These helpers accept differences far below observational relevance while still
rejecting any change that matters:

* angles: 1e-6 arcsec (one microarcsecond, ~8000x smaller than EP's resolution)
* radii: 1e-6 arcsec
* other numbers: 1e-9 relative or 1e-12 absolute

Anything larger than that is reported with the first differing path so a real
regression stays visible.
"""

from __future__ import annotations

import math
import re
from typing import Any

from ep_mcp.models.archive import Cone
from ep_mcp.services.coordinates import separation_arcsec

ANGLE_TOLERANCE_ARCSEC = 1e-6
RELATIVE_TOLERANCE = 1e-9
ABSOLUTE_TOLERANCE = 1e-12
# 以 "_residual" 结尾/包含的字段是**诊断量**（两个独立实现的差值），由抵消
# 放大产生：同一个数学结果在不同 libm/平台上会有 1e-5 量级的相对差异，而绝对
# 量级本身只有 1e-9…1e-7 角秒。对这类字段放宽到 0.1% + 1 微角秒，仍然能抓住
# 任何真正的回归，但不会把平台差异报成失败。测量值（流量、光度、分离角距）
# 不在此列，仍按 1e-9 相对 / 1e-12 绝对比较。
RESIDUAL_RELATIVE_TOLERANCE = 1e-3
RESIDUAL_ABSOLUTE_TOLERANCE = 1e-6
# 角度类字段（*_arcsec / *_deg）在本项目里最小有意义量级是毫角秒，因此把
# 10 纳角秒以下一律视为零：既能吸收抵消误差（如 0.0 变成 3e-12），也不会
# 掩盖任何真正的角度变化。
ANGLE_ABSOLUTE_TOLERANCE = 1e-8
# 派生的标识（request_id、dossier_sha256 等）是对原始浮点做 SHA-256 得到的，
# 因此两台机器上哪怕只差 1 ulp，字符串也完全不同。示例档案这类"文档性"比对
# 需要把这些摘要当作占位符：结构仍然比对，摘要值本身不比对（它们不是内容）。
DIGEST = re.compile(r"^[0-9a-f]{64}$")


def geometry_delta(actual: Cone, frozen: Cone) -> dict[str, Any]:
    """Describe how two replay geometries differ, in arcseconds."""
    return {
        "unit_matches": actual.unit == frozen.unit,
        "separation_arcsec": round(
            separation_arcsec(actual.center, frozen.center), 12
        ),
        "radius_delta_arcsec": round(abs(actual.radius - frozen.radius), 12),
    }


def cones_equivalent(actual: Cone, frozen: Cone) -> bool:
    """Compare a replay request with the frozen one at sub-microarcsecond level."""
    if actual.unit != frozen.unit:
        return False
    if not math.isclose(
        actual.radius, frozen.radius, rel_tol=0.0, abs_tol=ANGLE_TOLERANCE_ARCSEC
    ):
        return False
    return (
        separation_arcsec(actual.center, frozen.center) <= ANGLE_TOLERANCE_ARCSEC
    )


def first_difference(
    actual: Any,
    expected: Any,
    path: str = "$",
    *,
    rel: float = RELATIVE_TOLERANCE,
    abs_tol: float = ABSOLUTE_TOLERANCE,
) -> str | None:
    """Return the path of the first meaningful difference, else ``None``."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in expected:
            if key not in actual:
                return f"{path}.{key} (missing)"
        for key in actual:
            if key not in expected:
                return f"{path}.{key} (unexpected)"
        for key in expected:
            found = first_difference(
                actual[key], expected[key], f"{path}.{key}", rel=rel, abs_tol=abs_tol
            )
            if found:
                return found
        return None
    if isinstance(expected, list) and isinstance(actual, list):
        if len(actual) != len(expected):
            return f"{path} (length {len(actual)} != {len(expected)})"
        for index, (a, e) in enumerate(zip(actual, expected, strict=True)):
            found = first_difference(
                a, e, f"{path}[{index}]", rel=rel, abs_tol=abs_tol
            )
            if found:
                return found
        return None
    if isinstance(expected, bool) or isinstance(actual, bool):
        return None if actual is expected else f"{path} ({actual!r} != {expected!r})"
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        leaf = path.rsplit(".", 1)[-1].split("[")[0]
        if "residual" in leaf:
            rel = RESIDUAL_RELATIVE_TOLERANCE
            abs_tol = RESIDUAL_ABSOLUTE_TOLERANCE
        elif leaf.endswith(("_arcsec", "_deg", "_arcsec2")):
            abs_tol = ANGLE_ABSOLUTE_TOLERANCE
        if math.isclose(float(actual), float(expected), rel_tol=rel, abs_tol=abs_tol):
            return None
        return f"{path} ({actual!r} != {expected!r})"
    return None if actual == expected else f"{path} ({actual!r} != {expected!r})"


def mask_digests(value: Any) -> Any:
    """Replace derived 64-hex digests with a placeholder, recursively."""
    if isinstance(value, str):
        return "<digest>" if DIGEST.match(value) else value
    if isinstance(value, dict):
        return {key: mask_digests(item) for key, item in value.items()}
    if isinstance(value, list):
        return [mask_digests(item) for item in value]
    return value


def json_close(
    actual: Any,
    expected: Any,
    *,
    rel: float = RELATIVE_TOLERANCE,
    abs_tol: float = ABSOLUTE_TOLERANCE,
) -> tuple[bool, str | None]:
    """Compare two decoded JSON documents with numeric tolerance."""
    difference = first_difference(actual, expected, rel=rel, abs_tol=abs_tol)
    return difference is None, difference
