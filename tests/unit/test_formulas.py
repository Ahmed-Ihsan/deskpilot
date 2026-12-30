"""Formulas in answers, and Arabic lists that stay inside the window."""

import pytest
from test_popup import _app

from deskpilot.core.formulas import readable
from deskpilot.ui.widgets.conversation import USER_COLOR, ConversationView

LRI, PDI, NBSP = "\u2066", "\u2069", "\u00a0"


def plain(text: str) -> str:
    return readable(text).replace(LRI, "").replace(PDI, "").replace(NBSP, " ").replace("\u2060", "")


@pytest.mark.parametrize(("source", "shown"), [
    (r"$$x^3 - 6x^2 + 11x - 6 = 0$$", "x³ - 6x² + 11x - 6 = 0"),
    (r"$$\frac{1}{x_1} + \frac{1}{x_2}$$", "1/x₁ + 1/x₂"),
    (r"$x_1, x_2, x_3$", "x₁, x₂, x₃"),
    (r"$f(x) = \sin(x^2)$", "f(x) = sin(x²)"),
    (r"$f''(x)$", "f″(x)"),
    (r"$x = \frac{\pi}{4}$", "x = π/4"),
    (r"$x = \frac{-b \pm \sqrt{b^2 - 4ac}}{2a}$", "x = (-b ± √(b² - 4ac))/(2a)"),
    (r"\(a \leq b\) و \[\int_0^1 x\,dx\]", "a ≤ b و ∫₀¹ x dx"),
    (r"$\sum_{i=1}^{n} i$", "∑ᵢ₌₁ⁿ i"),
    (r"$\lim_{x \to 0} \frac{\sin x}{x} = 1$", "lim_(x→0) (sin x)/x = 1"),
    (r"$e^{-x^2}$", "e^(-x²)"),
    (r"$\sqrt[3]{8} = 2$", "³√8 = 2"),
    (r"$\frac{1}{2}x$", "(1/2)x"),
    (r"$\text{السرعة} = \frac{d}{t}$", "السرعة = d/t"),
    (r"$\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}$", "(1 2; 3 4)"),
    (r"$90^\circ$", "90°"),
    (r"$\unknown{x} + \alpha$", "unknown x + α"),
    ("$$\nx^2\n$$", "x²"),
    (r"$50\%$", "50%"),
])
def test_a_formula_is_shown_as_it_is_read(source, shown):
    assert plain(source) == shown


def test_a_fraction_is_not_broken_at_its_line():
    assert readable("$a/b$") == f"{LRI}a/\u2060b{PDI}"


@pytest.mark.parametrize("text", [
    "It costs $5 and $10.", "from $5-$10", "echo $HOME:$PATH", "`$x^2$`", "```\na = $x^2$\n```", "```\n$x^2$",
    "unfinished $x^2", "$ x $", "a_b and c^2", "$$", "", r"C:\new\(old", "$x^{2$",
])
def test_what_is_no_formula_stays_as_it_is(text):
    assert readable(text) == text


def test_deep_nesting_does_no_harm():
    text = "$" + "{" * 5000 + "x" + "}" * 5000 + "$"
    assert readable(text) == text
    assert plain("$" + "x^" * 5000 + "2$")


def test_a_formula_keeps_its_direction_and_is_not_torn_apart():
    shown = readable("قيمة $a + b$ هنا")
    assert shown == f"قيمة {LRI}a{NBSP}+{NBSP}b{PDI} هنا"


@pytest.fixture
def view():
    view = ConversationView()
    view.resize(488, 380)
    view.show()
    yield view
    view.deleteLater()


ITEM = "المسألة الأولى: إذا كانت الدالة معرفة على مجموعة الأعداد الحقيقية فاحسب المشتقة الثانية عند النقطة المعطاة ثم ارسمها. "


@pytest.mark.parametrize("text", [f"1. {ITEM * 2}\n2. {ITEM * 2}", f"- {ITEM * 2}\n  - {ITEM * 2}", "1. " + "An English item. " * 20])
def test_lists_fit_and_the_bubble_stays_behind_its_question(view, text):
    view.add_line("سؤال", USER_COLOR)
    view.append_assistant(text)
    _app.processEvents()
    assert view.horizontalScrollBar().maximum() == 0
    block, seen = view.document().begin(), 0
    while block.isValid():
        for i in range(block.layout().lineCount()):
            line = block.layout().lineAt(i).naturalTextRect().translated(block.layout().position())
            assert 0 <= line.left() and line.right() <= view.viewport().width()
            seen += 1
        block = block.next()
    assert seen > 3


def test_formulas_reach_the_answer_and_do_not_turn_an_arabic_line(view):
    view.append_assistant(r"$x_1$ هو **الجذر $x^2$**" + "\n`$y^2$`")
    first = view.document().begin()
    assert first.text().replace(LRI, "").replace(PDI, "") == "x₁ هو الجذر x²"
    assert first.blockFormat().layoutDirection().name == "RightToLeft"
    assert first.next().text() == "$y^2$"
