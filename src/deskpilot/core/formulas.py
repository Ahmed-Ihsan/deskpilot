"""The LaTeX formulas that the models write, as plain characters: ``$\\frac{1}{x_1}$`` becomes 1/x₁.

Only what stands between math marks is changed, and never code. What cannot be read stays as written.
"""

from __future__ import annotations

import re

#: The lengths are limited so that a broken answer full of open marks cannot take seconds.
_FORMULA = re.compile(
    r"(?P<code>```.*?(?:```|\Z)|`[^`\n]+`)"
    r"|\$\$(?P<display>[^$]{1,1000}?)\$\$"
    r"|\\\[(?P<brackets>.{1,1000}?)\\\]"
    r"|\\\((?P<parens>[^\n]{1,1000}?)\\\)"
    # Like Pandoc, so that prices and shell variables are left alone.
    r"|(?<![$\\\w])\$(?![\s$])(?P<inline>(?:[^$\\\n]|\\.){1,1000}?)(?<!\s)\$(?![$\w])",
    re.DOTALL)
_TOKEN = re.compile(r"\\[A-Za-z]+\*?\s*|\\.|\s+|.", re.DOTALL)
_MAX_DEPTH = 40
_LTR, _END, _NBSP, _JOINER = "\u2066", "\u2069", "\u00a0", "\u2060"
#: A longer formula may be broken at its spaces.
_KEEP_TOGETHER = 40

_HIGH = str.maketrans("0123456789+-=()abcdefghijklmnoprstuvwxyzT", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᵀ")
_LOW = str.maketrans("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")

_SYMBOLS = dict(pair.split(":") for pair in (
    "alpha:α beta:β gamma:γ delta:δ epsilon:ε varepsilon:ε zeta:ζ eta:η theta:θ vartheta:ϑ iota:ι kappa:κ lambda:λ "
    "mu:μ nu:ν xi:ξ pi:π rho:ρ sigma:σ tau:τ upsilon:υ phi:φ varphi:φ chi:χ psi:ψ omega:ω "
    "Gamma:Γ Delta:Δ Theta:Θ Lambda:Λ Xi:Ξ Pi:Π Sigma:Σ Phi:Φ Psi:Ψ Omega:Ω "
    "infty:∞ partial:∂ nabla:∇ int:∫ iint:∬ oint:∮ sum:∑ prod:∏ forall:∀ exists:∃ emptyset:∅ varnothing:∅ "
    "cdot:· circ:∘ degree:° angle:∠ ldots:… dots:… cdots:⋯ hbar:ℏ ell:ℓ prime:′ neg:¬ lnot:¬ "
    "langle:⟨ rangle:⟩ lfloor:⌊ rfloor:⌋ lceil:⌈ rceil:⌉ vert:| mid:| Vert:‖ lbrace:{ rbrace:}").split())
#: These stand between two things and get a space on both sides.
_RELATIONS = dict(pair.split(":") for pair in (
    "times:× div:÷ pm:± mp:∓ leq:≤ le:≤ geq:≥ ge:≥ neq:≠ ne:≠ approx:≈ equiv:≡ sim:∼ propto:∝ to:→ rightarrow:→ "
    "leftarrow:← Rightarrow:⇒ implies:⇒ Leftrightarrow:⇔ iff:⇔ leftrightarrow:↔ mapsto:↦ in:∈ notin:∉ subset:⊂ "
    "subseteq:⊆ supset:⊃ cup:∪ cap:∩ setminus:∖ land:∧ wedge:∧ lor:∨ vee:∨ oplus:⊕ otimes:⊗ perp:⊥ parallel:∥ "
    "ll:≪ gg:≫ cong:≅ therefore:∴").split())
_FUNCTIONS = frozenset(
    "sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh log ln exp lim max min sup inf det gcd deg dim ker mod "
    "arg".split())
_WORDS = frozenset("text textbf textit mathrm mathbf mathit mathsf mathcal mathbb boldsymbol operatorname boxed".split())
_ACCENTS = {"vec": "\u20d7", "hat": "\u0302", "bar": "\u0304", "overline": "\u0304", "tilde": "\u0303", "dot": "\u0307",
            "ddot": "\u0308"}
_NOTHING = frozenset("left right big Big bigg Bigg displaystyle textstyle limits nolimits".split())
_FENCES = {"pmatrix": "()", "bmatrix": "[]", "vmatrix": "||", "cases": "{ "}


class _Unreadable(ValueError):
    pass


def readable(text: str) -> str:
    """``text`` with its formulas as plain characters, each kept left to right inside Arabic."""
    return _FORMULA.sub(_replace, text)


def _replace(match: re.Match[str]) -> str:
    source = next((match[name] for name in ("display", "brackets", "parens", "inline") if match[name]), None)
    if source is None:
        return match[0]
    try:
        shown = _Reader(source).read()
    except _Unreadable:
        return match[0]
    if not shown:
        return match[0]
    if len(shown) <= _KEEP_TOGETHER:
        shown = shown.replace(" ", _NBSP).replace("/", "/" + _JOINER)
    return f"{_LTR}{shown}{_END}"


class _Reader:
    def __init__(self, source: str) -> None:
        self._tokens = _TOKEN.findall(source)
        self._at = 0
        self._depth = 0

    def read(self) -> str:
        shown = self._until(None)
        shown = re.sub(r"\s+", " ", shown).strip()
        return re.sub(r"(?<=[(\[]) | (?=[)\];,])", "", shown)

    def _peek(self) -> str | None:
        return self._tokens[self._at] if self._at < len(self._tokens) else None

    def _until(self, end: str | None) -> str:
        """Everything up to ``end``, which is consumed; None reads to the end of the formula."""
        parts: list[str] = []
        while (token := self._peek()) != end:
            if token is None or token == "}":
                raise _Unreadable("a brace is missing")
            parts.append(self._next())
        self._at += 1
        return "".join(parts)

    def _next(self) -> str:
        """The next piece, with everything that belongs to it."""
        self._depth += 1
        if self._depth > _MAX_DEPTH:
            raise _Unreadable("nested too deeply")
        try:
            token = self._tokens[self._at]
            self._at += 1
            if token == "{":
                return self._until("}")
            if token in "^_":
                return self._script(token)
            if token == "'":
                return self._primes()
            if token[0] == "\\" and len(token) > 1:
                return self._command(token[1:])
            return {"*": "∗", "~": " ", "&": " "}.get(token, token)
        finally:
            self._depth -= 1

    def _argument(self) -> str:
        """What a command or script applies to: a group in braces or one piece."""
        while (token := self._peek()) is not None and token.isspace():
            self._at += 1
        if token is None or token == "}":
            raise _Unreadable("something is missing")
        return re.sub(r"\s+", " ", self._next()).strip()

    def _primes(self) -> str:
        count = 1
        while self._peek() == "'":
            self._at += 1
            count += 1
        return {1: "′", 2: "″", 3: "‴"}.get(count, "′" * count)

    def _script(self, mark: str) -> str:
        words = self._argument().replace(" ", "")
        if mark == "^" and words in ("∘", "°"):
            return "°"
        if mark == "^" and words and not words.strip("′"):
            return words
        table = _HIGH if mark == "^" else _LOW
        if all(ord(c) in table for c in words):
            return words.translate(table)
        return mark + (words if len(words) == 1 else f"({words})")

    def _command(self, token: str) -> str:
        name = token.rstrip().rstrip("*")
        if not name.isalpha():
            return {"\\": "; ", ",": " ", ";": " ", ":": " ", " ": " ", "!": "", "|": "‖"}.get(token, token)
        if name in _SYMBOLS:
            return _SYMBOLS[name]
        if name in _RELATIONS:
            return f" {_RELATIONS[name]} "
        if name in _NOTHING:
            if name in ("left", "right") and self._peek() == ".":  # an invisible bracket
                self._at += 1
            return ""
        if name in ("quad", "qquad"):
            return "  "
        if name in ("frac", "dfrac", "tfrac"):
            return self._fraction()
        if name == "sqrt":
            return self._root()
        if name in ("binom", "dbinom"):
            return f"C({self._argument()}, {self._argument()})"
        if name in _WORDS:
            return self._argument()
        if name in _ACCENTS:
            words = self._argument()
            return words + _ACCENTS[name] if len(words) == 1 else words
        if name in ("begin", "end"):
            fence = _FENCES.get(self._argument().rstrip("*"), "")
            return fence and (fence[0] if name == "begin" else fence[1])
        follows = self._peek()
        return name + (" " if follows is not None and (follows.isalnum() or follows[0] in "\\{") else "")

    def _fraction(self) -> str:
        shown = f"{_grouped(self._argument())}/{_grouped(self._argument())}"
        follows = self._peek()
        return f"({shown})" if follows is not None and (follows.isalnum() or follows in "^_") else shown

    def _root(self) -> str:
        degree = ""
        if self._peek() == "[":
            self._at += 1
            words = self._until("]").strip()
            degree = words.translate(_HIGH) if all(ord(c) in _HIGH for c in words) else f"({words})"
        return f"{degree}√{_grouped(self._argument())}"


def _grouped(words: str) -> str:
    """In brackets unless it is a single number or name with its index or power."""
    single = re.fullmatch(r"-?(?:\d+(?:[.,]\d+)?|\w)[′″⁰¹²³⁴-⁹₀-₉ₐ-ₜᵢⱼᵣᵤᵥⁱⁿ]*|\w{2,}", words)
    mixed = re.match(r"\d+[^\W\d]", words)  # 2a is a product
    return words if single and not mixed else f"({words})"
