"""Barcodes without extra packages: Code 128 (for location, handling unit and carton labels) drawn as SVG, and
a GS1 element string reader for supplier barcodes (GTIN, batch, expiry, quantity, SSCC).

Pure functions; tested in tests/test_calculations.py.
"""

import base64
import calendar
import re
from datetime import date

# Code 128 symbol widths (bar, space, bar, space, bar, space) for values 0-105, then the stop pattern.
CODE128 = (
	"212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 "
	"113222 123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 "
	"212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 "
	"113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 "
	"314111 221411 431111 111224 111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 "
	"241211 221114 413111 241112 134111 111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 "
	"214121 412121 111143 111341 131141 114113 114311 411113 411311 113141 114131 311141 411131 211412 211214 "
	"211232 2331112"
).split()
START_B, START_C, CODE_B, CODE_C, STOP = 104, 105, 100, 99, 106


def _digits_run(text: str, i: int) -> int:
	n = 0
	while i + n < len(text) and text[i + n].isdigit():
		n += 1
	return n


def code128_values(text: str, code_set: str = "auto") -> list[int]:
	"""Symbol values for `text`: start, data, check, stop.

	Code set B carries text. In "auto", runs of digits switch to code set C, which packs two digits into one
	symbol: four or more at the start or end of the text, six or more inside it (a switch costs a symbol).
	"""
	if not text:
		raise ValueError("Nothing to encode")
	for ch in text:
		if not 32 <= ord(ch) <= 126:
			raise ValueError(f"Code 128 B can't encode {ch!r}")
	if code_set == "C" and not (text.isdigit() and len(text) % 2 == 0):
		raise ValueError("Code set C needs an even number of digits")
	values: list[int] = []
	i, current = 0, None
	while i < len(text):
		if code_set != "B":
			run = _digits_run(text, i)
			at_edge = i == 0 or i + run == len(text)
			use = run - (run % 2)
			if code_set == "C" or (use and run >= (4 if at_edge else 6)):
				if current is None:
					values.append(START_C)
				elif current != "C":
					values.append(CODE_C)
				current = "C"
				for k in range(i, i + use, 2):
					values.append(int(text[k : k + 2]))
				i += use
				continue
		if current is None:
			values.append(START_B)
		elif current != "B":
			values.append(CODE_B)
		current = "B"
		values.append(ord(text[i]) - 32)
		i += 1
	check = values[0] + sum(pos * v for pos, v in enumerate(values[1:], start=1))
	return [*values, check % 103, STOP]


def code128_modules(text: str, code_set: str = "auto") -> str:
	"""The barcode as a string of 1 (bar) and 0 (space) modules, without quiet zones."""
	out = []
	for value in code128_values(text, code_set):
		for n, width in enumerate(CODE128[value]):
			out.append(("1" if n % 2 == 0 else "0") * int(width))
	return "".join(out)


def _esc(s: str) -> str:
	return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def code128_svg(
	text: str, module: float = 2.0, height: float = 60.0, show_text: bool = True, quiet: int = 10
) -> str:
	"""An SVG drawing of the barcode, sized in user units (one module = `module` units wide)."""
	modules = code128_modules(text)
	width = (len(modules) + 2 * quiet) * module
	text_h = 16 if show_text else 0
	bars, x, i = [], quiet * module, 0
	while i < len(modules):
		if modules[i] == "1":
			j = i
			while j < len(modules) and modules[j] == "1":
				j += 1
			bars.append(
				f'<rect x="{x + i * module:g}" y="0" width="{(j - i) * module:g}" height="{height:g}"/>'
			)
			i = j
		else:
			i += 1
	label = (
		f'<text x="{width / 2:g}" y="{height + 13:g}" font-family="monospace" font-size="13" text-anchor="middle">{_esc(text)}</text>'
		if show_text
		else ""
	)
	return (
		f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:g} {height + text_h:g}" width="{width:g}" '
		f'height="{height + text_h:g}"><rect width="100%" height="100%" fill="#fff"/><g fill="#000">{"".join(bars)}</g>{label}</svg>'
	)


def svg_data_uri(svg: str) -> str:
	return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


# ---------------------------------------------------------------- GS1
GS = "\x1d"
# application identifier -> (fixed length or None, max length, name)
GS1_AI = {
	"00": (18, 18, "sscc"),
	"01": (14, 14, "gtin"),
	"02": (14, 14, "content_gtin"),
	"10": (None, 20, "batch"),
	"11": (6, 6, "production_date"),
	"13": (6, 6, "packaging_date"),
	"15": (6, 6, "best_before"),
	"17": (6, 6, "expiry"),
	"20": (2, 2, "variant"),
	"21": (None, 20, "serial"),
	"22": (None, 20, "cpv"),
	"30": (None, 8, "count"),
	"37": (None, 8, "units"),
	"240": (None, 30, "additional_id"),
	"241": (None, 30, "customer_part"),
	"400": (None, 30, "order"),
	"410": (13, 13, "ship_to_gln"),
	"414": (13, 13, "location_gln"),
}
DATE_AIS = {"production_date", "packaging_date", "best_before", "expiry"}
SYMBOLOGY = re.compile(r"^\][A-Za-z][0-9]")


def gtin_check_digit(body: str) -> int:
	"""GS1 mod-10 check digit for the digits before it."""
	total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
	return (10 - total % 10) % 10


def gtin_valid(code: str) -> bool:
	return (
		bool(code)
		and code.isdigit()
		and len(code) in (8, 12, 13, 14)
		and gtin_check_digit(code[:-1]) == int(code[-1])
	)


def gtin_forms(code: str) -> list[str]:
	"""The ways a GTIN may be stored on an item: as scanned, as GTIN-14 and without leading zeros (EAN-13, UPC)."""
	if not code or not code.isdigit():
		return [code] if code else []
	forms = [code, code.zfill(14)]
	stripped = code.lstrip("0")
	for n in (13, 12, 8):
		if len(stripped) <= n:
			forms.append(stripped.zfill(n))
	out = []
	for f in forms:
		if f not in out:
			out.append(f)
	return out


def gs1_date(yymmdd: str, today=None) -> date | None:
	"""GS1 dates: a day of 00 means the end of the month; the century follows the GS1 sliding window."""
	if not (yymmdd and len(yymmdd) == 6 and yymmdd.isdigit()):
		return None
	yy, mm, dd = int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:])
	if not 1 <= mm <= 12:
		return None
	today = today or date.today()
	century = today.year // 100 * 100
	diff = yy - today.year % 100
	if diff >= 51:
		century -= 100
	elif diff <= -50:
		century += 100
	year = century + yy
	last = calendar.monthrange(year, mm)[1]
	if dd == 0:
		dd = last
	if dd > last:
		return None
	return date(year, mm, dd)


def _ai_at(data: str, i: int):
	for size in (4, 3, 2):
		key = data[i : i + size]
		if key in GS1_AI:
			return key
		# 31nn-36nn: measures with n decimals (net weight 310n, gross 330n...)
		if size == 4 and len(key) == 4 and key.isdigit() and key[:2] in ("31", "32", "33", "34", "35", "36"):
			return key
	return None


def gs1_parse(raw: str, today=None) -> dict | None:
	"""Read a GS1 element string: "(01)09501101530003(17)261231(10)AB12", or the raw form a scanner sends
	("]C1", "]d2" or "]Q3" first, with GS between variable-length fields). Returns None when it isn't GS1."""
	if not raw:
		return None
	text = raw.strip()
	ais: dict[str, str] = {}
	if text.startswith("("):
		for ai, value in re.findall(r"\((\d{2,4})\)([^(]*)", text):
			ais[ai] = value.strip()
	else:
		had_prefix = bool(SYMBOLOGY.match(text))
		if had_prefix:
			text = text[3:]
		text = text.replace("<GS>", GS).replace("\\x1d", GS)
		if not had_prefix and GS not in text and not re.match(r"^(00|01|02)\d{14,18}", text):
			return None
		i = 0
		while i < len(text):
			if text[i] == GS:
				i += 1
				continue
			ai = _ai_at(text, i)
			if not ai:
				return None
			i += len(ai)
			fixed, longest, _name = GS1_AI.get(ai, (6, 6, "measure"))
			if fixed:
				value = text[i : i + fixed]
				if len(value) != fixed:
					return None
				i += fixed
			else:
				end = text.find(GS, i)
				end = len(text) if end < 0 else end
				value = text[i : min(end, i + longest)]
				i += len(value)
			ais[ai] = value
	if not ais:
		return None
	out: dict = {"ais": ais}
	for ai, value in ais.items():
		fixed, _longest, name = GS1_AI.get(ai, (6, 6, "measure"))
		if name in DATE_AIS:
			out[name] = gs1_date(value, today)
		elif name == "measure" and value.isdigit():
			decimals = int(ai[3])
			kind = {"310": "net_weight_kg", "330": "gross_weight_kg"}.get(ai[:3], f"measure_{ai[:3]}")
			out[kind] = int(value) / (10**decimals)
		elif name in ("count", "units") and value.isdigit():
			out["qty"] = int(value)
		else:
			out[name] = value
	if out.get("gtin"):
		out["gtin_valid"] = gtin_valid(out["gtin"])
	return out
