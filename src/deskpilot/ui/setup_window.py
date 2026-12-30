"""The first start: who, what for, and one button that prepares everything. No terminal needed.

The window only asks and shows. ``app.py`` does the work and calls the ``show_...`` methods.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from deskpilot.core.specialties import BUILT_IN, Specialty
from deskpilot.profile import Profile
from deskpilot.setup.engine import DOWNLOAD_PAGE
from deskpilot.setup.installer import Part
from deskpilot.setup.plan import GB, Machine, Plan, download_gb, hears_speech
from deskpilot.ui.strings import Language, translator
from deskpilot.ui.theme import FONT_FAMILIES, icon, load_fonts, stylesheet, use_accent
from deskpilot.ui.widgets import Act, Companion, DragHeader, SkyCard

SIZE = QSize(680, 600)
_PAGES = ("who", "what", "prepare", "pack", "ready")
_STEPS = 3
OTHER = "other"


class SetupWindow(QWidget):
    #: start preparing with these choices; ``description`` is that of a specialty still to be written
    prepare_wanted = Signal(object, str)
    #: write a specialty from this description
    pack_wanted = Signal(str)
    #: everything is chosen: the profile, and whether the models are there
    finished = Signal(object)
    closed = Signal()

    def __init__(self, profile: Profile, language: Language, machine: Machine,
                 plan_for: Callable[[Profile], Plan], installed: Sequence[str] = (), page: str = "who",
                 opacity: float = 0.97) -> None:
        super().__init__()
        self.profile = replace(profile, language=language)
        self.description = ""
        self.pack: Specialty | None = None
        self._machine, self._plan_for, self._installed = machine, plan_for, tuple(installed)
        self._opacity = opacity
        self._only_pack = page == "pack"
        self._prepared = False
        self._parts: Sequence[Part] = ()
        self._chosen = profile.specialty if profile.ready or profile.specialty != "general" else ""
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("DeskPilot")
        self.setFixedSize(SIZE)
        load_fonts()
        font = QFont(self.font())
        font.setFamilies(FONT_FAMILIES)
        self.setFont(font)
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._card: QWidget | None = None
        self._build(page)
        if screen := QGuiApplication.primaryScreen():
            self.move(screen.availableGeometry().center() - self.rect().center())

    # ------------------------------------------------------------ what is shown

    @property
    def page(self) -> str:
        return _PAGES[self._stack.currentIndex()]

    def go_to(self, page: str) -> None:
        if page == "prepare":
            self._fill_prepare()
        self._stack.setCurrentIndex(_PAGES.index(page))
        for i, dot in enumerate(self._dots):
            dot.setStyleSheet(f"background: {'#ffffff' if i <= min(_PAGES.index(page), _STEPS - 1) else 'rgba(255,255,255,60)'};"
                              "border-radius: 3px;")
            dot.setVisible(page in _PAGES[:_STEPS])
        self._language_button.setVisible(page == "who")
        self._card.set_quiet(page in ("who", "what", "pack"))  # there is something in front of the tower
        self._forward[page].setFocus()

    def show_parts(self, parts: Sequence[Part]) -> None:
        """How far the download is."""
        self._parts = parts
        self._alarm.hide()
        for part in parts:
            row = self._rows.get(part.key)
            if row is None:
                continue
            if part.ready:
                row.setText(self._t("setup_done_part"))
            elif part.done:
                row.setText(self._t("setup_of", done=f"{part.done / GB:.1f}", total=f"{part.total / GB:.1f}"))
        whole = sum(part.total for part in parts) or 1
        done = sum(part.total if part.ready else part.done for part in parts)
        self._bar.setValue(round(1000 * min(1.0, done / whole)) if not all(part.ready for part in parts) else 1000)

    def show_problem(self, kind: str, detail: str = "") -> None:
        """``kind`` of a SetupError; "" when it is over."""
        self._alarm.setVisible(bool(kind))
        self._page_button.setVisible(kind == "engine_page")
        if not kind:
            return
        key = "setup_failed_model" if kind == "model" else f"setup_{kind}"
        self._alarm.setText(self._t(key, need=detail))
        if kind != "engine_page":  # that one goes on by itself
            self._go.setText(self._t("setup_again"))
            self._go.show()
            self._skip.show()
            self._owls["prepare"].play(Act.SAD)

    def show_pack(self, pack: Specialty | None) -> None:
        """The specialty the model wrote, for the user to judge; None if that failed."""
        self.pack = pack
        self._pack_field.setEnabled(True)
        self._pack_build.setEnabled(True)
        self._pack_build.setText(self._t("pack_retry"))
        self._pack_card.setVisible(pack is not None)
        self._pack_accept.setVisible(pack is not None)
        self._pack_build.setProperty("primary", "false" if pack is not None else "true")
        self._pack_build.setProperty("quiet", "true" if pack is not None else "false")
        self._pack_build.style().unpolish(self._pack_build)
        self._pack_build.style().polish(self._pack_build)
        if pack is None:
            self._pack_note.setText(self._t("pack_failed"))
            return
        language = self.profile.language
        self._pack_note.setText(self._t("pack_review"))
        self._pack_name.setText(pack.name.of(language))
        self._pack_about.setText(pack.about.of(language))
        self._pack_actions.setText("\n".join(
            f"•  {action.label.of(language)}: {action.task.of(language) if action.task else ''}" for action in pack.actions))
        how = pack.how.of(language) if pack.how is not None else pack.instructions
        self._pack_how.setText(f"{self._t('pack_how')}: {how}\n{self._t('pack_rules')}")
        self._owls["pack"].wear(pack.outfit)

    def show_ready(self) -> None:
        self._prepared = True
        self._owls["ready"].wear(self.profile.pack.outfit)
        self.go_to("ready")

    # ------------------------------------------------------------ building

    def _build(self, page: str) -> None:
        """All pages, in the language and colour chosen so far. Done again when one of them changes."""
        use_accent(self.profile.companion)
        self._t = translator(self.profile.language, self.profile.address, self.profile.voice)  # type: ignore[arg-type]
        self.setStyleSheet(stylesheet())
        self.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if self.profile.language == "ar" else Qt.LayoutDirection.LeftToRight)
        if self._card is not None:
            self._outer.removeWidget(self._card)
            self._card.hide()
            self._card.deleteLater()
        self._owls: dict[str, Companion] = {}
        self._forward: dict[str, QPushButton] = {}  # the button Enter should press
        card = SkyCard(self, self._opacity, "lion" if self.profile.companion == "leo" else "moon")
        self._card = card
        self._outer.addWidget(card)
        column = QVBoxLayout(card)
        column.setContentsMargins(34, 14, 34, 24)
        column.setSpacing(6)

        header = DragHeader()
        top = QHBoxLayout(header)
        top.setContentsMargins(0, 0, 0, 0)
        self._language_button = self._button("English" if self.profile.language == "ar" else "العربية", "quiet")
        self._language_button.clicked.connect(self._switch_language)
        close = QPushButton()
        close.setProperty("compact", "true")
        close.setIcon(icon("close"))
        close.setIconSize(QSize(16, 16))
        close.setToolTip(self._t("setup_skip"))
        close.setAccessibleName(self._t("setup_skip"))
        close.clicked.connect(self.close)
        self._dots = [QLabel() for _ in range(_STEPS)]
        top.addWidget(self._language_button)
        top.addStretch(1)
        for dot in self._dots:
            dot.setFixedSize(26, 6)
            top.addWidget(dot)
        top.addStretch(1)
        top.addWidget(close)
        column.addWidget(header)

        self._stack = QStackedWidget()
        for build in (self._who_page, self._what_page, self._prepare_page, self._pack_page, self._ready_page):
            self._stack.addWidget(build())
        column.addWidget(self._stack, 1)
        self.go_to(page)
        card.show()

    def _who_page(self) -> QWidget:
        page, column = self._page("setup_who")
        row = QHBoxLayout()
        row.setSpacing(16)
        group = QButtonGroup(page)
        self.companions: dict[str, QPushButton] = {}
        for name in ("luna", "leo"):
            use_accent(name)  # each in its own colour
            owl = Companion(who=name, side=190)
            use_accent(self.profile.companion)
            tile = self._tile(owl, self._t(f"setup_{name}"), self._t(f"setup_{name}_means"))
            tile.setChecked(name == self.profile.companion)
            tile.setMinimumHeight(268)
            tile.clicked.connect(lambda _=False, chosen=name: self._choose(companion=chosen))
            group.addButton(tile)
            self.companions[name] = tile
            self._owls[name] = owl
            row.addWidget(tile)
        column.addLayout(row)
        column.addSpacing(10)
        ask = QHBoxLayout()
        ask.setSpacing(10)
        words = QLabel(self._t("setup_address"))
        words.setObjectName("tileTitle")
        ask.addWidget(words)
        self.addresses: dict[str, QPushButton] = {}
        forms = QButtonGroup(page)
        for form in ("f", "m"):
            button = self._button(self._t(f"setup_{form}"), "segment")
            button.setCheckable(True)
            button.setChecked(form == self.profile.address)
            button.clicked.connect(lambda _=False, chosen=form: self._choose(address=chosen))
            forms.addButton(button)
            self.addresses[form] = button
            ask.addWidget(button)
        ask.addStretch(1)
        column.addLayout(ask)
        column.addStretch(1)
        self._forward["who"] = self._bottom(column, None, "setup_next", lambda: self.go_to("what"))
        return page

    def _what_page(self) -> QWidget:
        page, column = self._page("setup_what")
        grid = QGridLayout()
        grid.setSpacing(12)
        self.specialties: dict[str, QPushButton] = {}
        group = QButtonGroup(page)
        language = self.profile.language
        for i, pack in enumerate(BUILT_IN):
            owl = Companion(who=self.profile.companion, outfit=pack.outfit, side=104)
            self._owls[pack.id] = owl
            tile = self._tile(owl, pack.name.of(language), pack.about.of(language), beside=True)
            tile.setMinimumHeight(122)
            tile.setChecked(pack.id == self._chosen)
            tile.clicked.connect(lambda _=False, chosen=pack.id: self._specialise(chosen))
            group.addButton(tile)
            self.specialties[pack.id] = tile
            grid.addWidget(tile, i // 2, i % 2)
        column.addLayout(grid)
        self.specialties[OTHER] = other = self._button(self._t("setup_other"), "segment")
        other.setCheckable(True)
        other.setChecked(self._chosen == OTHER)
        other.clicked.connect(lambda: self._specialise(OTHER))
        group.addButton(other)
        self.other_field = QLineEdit(self.description)
        self.other_field.setObjectName("field")
        self.other_field.setPlaceholderText(self._t("setup_other_hint"))
        self.other_field.setMaxLength(300)
        self.other_field.textEdited.connect(self._describe)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(other)
        row.addWidget(self.other_field, 1)
        column.addSpacing(4)
        column.addLayout(row)
        note = QLabel(self._t("setup_later"))
        note.setObjectName("screenNote")
        column.addWidget(note)
        column.addStretch(1)
        self._what_next = self._forward["what"] = self._bottom(column, "who", "setup_next", lambda: self.go_to("prepare"))
        self._specialise(self._chosen)
        return page

    def _prepare_page(self) -> QWidget:
        page, column = self._page("setup_prepare")
        row = QHBoxLayout()
        row.setSpacing(18)
        owl = self._owls["prepare"] = Companion(who=self.profile.companion, outfit=self.profile.pack.outfit, side=150)
        row.addWidget(owl, 0, Qt.AlignmentFlag.AlignTop)
        facts = QVBoxLayout()
        self._facts = QLabel()
        self._facts.setObjectName("body")
        self._facts.setWordWrap(True)
        facts.addWidget(self._facts)
        facts.addSpacing(8)
        self._row_grid = QGridLayout()
        self._row_grid.setVerticalSpacing(7)
        self._row_grid.setColumnStretch(0, 1)
        facts.addLayout(self._row_grid)
        facts.addStretch(1)
        row.addLayout(facts, 1)
        column.addLayout(row)
        self._bar = QProgressBar()
        self._bar.setRange(0, 1000)
        self._bar.setTextVisible(False)
        column.addSpacing(6)
        column.addWidget(self._bar)
        self._free = QLabel(self._t("setup_free"))
        self._free.setObjectName("screenNote")
        self._free.setWordWrap(True)
        column.addWidget(self._free)
        self._alarm = QLabel()
        self._alarm.setObjectName("alarm")
        self._alarm.setWordWrap(True)
        self._page_button = self._button(self._t("setup_open_page"), "segment")
        self._page_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(DOWNLOAD_PAGE)))
        column.addWidget(self._alarm)
        column.addWidget(self._page_button, 0, Qt.AlignmentFlag.AlignLeading)
        column.addStretch(1)
        buttons = QHBoxLayout()
        self._prepare_back = self._button(self._t("setup_back"), "quiet")
        self._prepare_back.clicked.connect(lambda: self.go_to("what"))
        self._skip = self._button(self._t("setup_skip"), "quiet")
        self._skip.clicked.connect(self.close)
        self._go = self._button(self._t("setup_go"), "primary")
        self._go.clicked.connect(self._prepare)
        self._forward["prepare"] = self._go
        buttons.addWidget(self._prepare_back)
        buttons.addStretch(1)
        buttons.addWidget(self._skip)
        buttons.addWidget(self._go)
        column.addLayout(buttons)
        self._rows: dict[str, QLabel] = {}
        return page

    def _pack_page(self) -> QWidget:
        page, column = self._page("pack_title")
        row = QHBoxLayout()
        row.setSpacing(16)
        owl = self._owls["pack"] = Companion(who=self.profile.companion, side=118)
        row.addWidget(owl, 0, Qt.AlignmentFlag.AlignTop)
        side = QVBoxLayout()
        self._pack_note = QLabel(self._t("pack_text"))
        self._pack_note.setObjectName("body")
        self._pack_note.setWordWrap(True)
        self._pack_field = QLineEdit(self.description)
        self._pack_field.setObjectName("field")
        self._pack_field.setPlaceholderText(self._t("setup_other_hint"))
        self._pack_field.setMaxLength(300)
        self._pack_field.returnPressed.connect(self._ask_for_pack)
        side.addWidget(self._pack_note)
        side.addSpacing(6)
        side.addWidget(self._pack_field)
        side.addStretch(1)
        row.addLayout(side, 1)
        column.addLayout(row)
        self._pack_card = QWidget()
        self._pack_card.setObjectName("panel")
        self._pack_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        inside = QVBoxLayout(self._pack_card)
        inside.setContentsMargins(16, 10, 16, 12)
        inside.setSpacing(4)
        self._pack_name, self._pack_about, self._pack_actions, self._pack_how = (QLabel() for _ in range(4))
        for label, name in ((self._pack_name, "tileTitle"), (self._pack_about, "screenNote"), (self._pack_actions, ""),
                            (self._pack_how, "screenNote")):
            label.setObjectName(name)
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)  # written by a model
            inside.addWidget(label)
        self._pack_card.hide()
        column.addWidget(self._pack_card)
        column.addStretch(1)
        buttons = QHBoxLayout()
        cancel = self._button(self._t("cancel"), "quiet")
        cancel.clicked.connect(self._cancel_pack)
        self._pack_build = self._button(self._t("pack_build"), "primary")
        self._pack_build.clicked.connect(self._ask_for_pack)
        self._pack_accept = self._button(self._t("pack_accept"), "primary")
        self._pack_accept.clicked.connect(self._accept_pack)
        self._pack_accept.hide()
        self._forward["pack"] = self._pack_field  # type: ignore[assignment]
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        buttons.addWidget(self._pack_build)
        buttons.addWidget(self._pack_accept)
        column.addLayout(buttons)
        return page

    def _ready_page(self) -> QWidget:
        page, column = self._page("setup_ready")
        self._owls["ready"] = owl = Companion(who=self.profile.companion, outfit=self.profile.pack.outfit, side=230)
        words = QLabel(self._t("setup_ready_text"))
        words.setObjectName("body")
        words.setWordWrap(True)
        words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(owl, 0, Qt.AlignmentFlag.AlignHCenter)
        column.addWidget(words)
        column.addStretch(1)
        start = self._button(self._t("setup_start"), "primary")
        start.clicked.connect(self._finish)
        self._forward["ready"] = start
        column.addWidget(start, 0, Qt.AlignmentFlag.AlignHCenter)
        return page

    # ------------------------------------------------------------ parts

    def _page(self, title: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        head = QLabel(self._t(title))
        head.setObjectName("pageTitle")
        head.setAlignment(Qt.AlignmentFlag.AlignHCenter if title == "setup_ready" else Qt.AlignmentFlag.AlignLeading)
        column.addWidget(head)
        return page, column

    @staticmethod
    def _button(words: str, kind: str) -> QPushButton:
        button = QPushButton(words)
        button.setProperty(kind, "true")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    @staticmethod
    def _tile(owl: Companion, title: str, note: str, beside: bool = False) -> QPushButton:
        """A large button with a companion in it."""
        tile = QPushButton()
        tile.setProperty("tile", "true")
        tile.setCheckable(True)
        tile.setCursor(Qt.CursorShape.PointingHandCursor)
        tile.setAccessibleName(f"{title}. {note}")
        owl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        head, text = QLabel(title), QLabel(note)
        head.setObjectName("tileTitle")
        text.setObjectName("screenNote")
        text.setWordWrap(True)
        inside: QLayout
        if beside:
            inside = QHBoxLayout(tile)
            words = QVBoxLayout()
            words.addStretch(1)
            words.addWidget(head)
            words.addWidget(text)
            words.addStretch(1)
            inside.addWidget(owl)
            inside.addLayout(words, 1)
        else:
            inside = QVBoxLayout(tile)
            for label in (head, text):
                label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            inside.addWidget(owl, 0, Qt.AlignmentFlag.AlignHCenter)
            inside.addWidget(head)
            inside.addWidget(text)
        inside.setContentsMargins(10, 6, 12, 10)
        for label in (head, text):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        return tile

    def _bottom(self, column: QVBoxLayout, back: str | None, words: str, go: Callable[[], None]) -> QPushButton:
        row = QHBoxLayout()
        if back is not None:
            button = self._button(self._t("setup_back"), "quiet")
            button.clicked.connect(lambda: self.go_to(back))
            row.addWidget(button)
        row.addStretch(1)
        forward = self._button(self._t(words), "primary")
        forward.clicked.connect(go)
        row.addWidget(forward)
        column.addLayout(row)
        return forward

    # ------------------------------------------------------------ choices

    def _switch_language(self) -> None:
        self._choose(language="en" if self.profile.language == "ar" else "ar")

    def _choose(self, **choice: str) -> None:
        self.profile = replace(self.profile, **choice)  # type: ignore[arg-type]
        self._build(self.page)
        if "companion" in choice:
            self._owls[self.profile.companion].play(Act.WAVE)

    def _specialise(self, chosen: str) -> None:
        self._chosen = chosen
        self.other_field.setEnabled(chosen == OTHER)
        if chosen and chosen != OTHER:
            self.profile = replace(self.profile, specialty=chosen)
            self._owls[chosen].play(Act.PROUD) if chosen in self._owls else None
        elif chosen == OTHER:
            self.profile = replace(self.profile, specialty="general")
            self.other_field.setFocus()
        self._what_next.setEnabled(bool(chosen) and (chosen != OTHER or len(self.description.strip()) >= 3))

    def _describe(self, text: str) -> None:
        self.description = text
        self._specialise(OTHER)

    def _fill_prepare(self) -> None:
        """What this computer has, what suits it, and what will be downloaded."""
        from deskpilot.setup.installer import parts_of

        plan = self._plan_for(self.profile)
        size = download_gb(plan.models, self._installed)
        lines = [self._t("setup_machine", memory=round(self._machine.memory_gb), free=round(self._machine.free_gb)),
                 self._t(f"setup_{plan.level}"), self._t("setup_size", size=f"{size:.0f}") if size else self._t("setup_nothing")]
        if not hears_speech(plan.voice_model):
            lines.append(self._t("setup_deaf"))
        self._facts.setText("\n".join(lines))
        while self._row_grid.count():
            self._row_grid.takeAt(0).widget().deleteLater()
        self._rows = {}
        for i, part in enumerate(parts_of(plan)):
            name, state = QLabel(self._t(f"setup_{part.key}")), QLabel(f"{part.total / GB:.1f} GB" if part.total else "")
            state.setObjectName("screenNote")
            self._row_grid.addWidget(name, i, 0)
            self._row_grid.addWidget(state, i, 1)
            self._rows[part.key] = state
        self._bar.setValue(0)
        self._bar.hide()
        self._free.hide()
        self._alarm.hide()
        self._page_button.hide()
        self._owls["prepare"].wear(self.profile.pack.outfit)

    def _prepare(self) -> None:
        self._go.hide()
        self._skip.hide()
        self._prepare_back.hide()
        self._alarm.hide()
        self._bar.show()
        self._free.show()
        self.prepare_wanted.emit(self.profile, self.description if self._chosen == OTHER else "")

    def ask_about_pack(self, description: str) -> None:
        """Show the page of a new specialty and start writing it."""
        self.description = description
        self._pack_field.setText(description)
        self.go_to("pack")
        if description:
            self._ask_for_pack()

    def _ask_for_pack(self) -> None:
        text = self._pack_field.text().strip()
        if len(text) < 3 or not self._pack_build.isEnabled():
            return
        self.description = text
        self._pack_field.setEnabled(False)
        self._pack_build.setEnabled(False)
        self._pack_build.setText(self._t("pack_building"))
        self._pack_accept.hide()
        self.pack_wanted.emit(text)

    def _accept_pack(self) -> None:
        assert self.pack is not None
        self.profile = self.profile.with_pack(self.pack)
        if self._only_pack:
            self._finish()
        else:
            self.show_ready()

    def _cancel_pack(self) -> None:
        if self._only_pack:
            self.close()
        else:
            self.show_ready()

    def _finish(self) -> None:
        self.profile = replace(self.profile, ready=True)
        self.finished.emit(self.profile)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.closed.emit()
        super().closeEvent(event)
