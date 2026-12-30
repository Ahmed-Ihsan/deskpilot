"""Panel that previews the action the agent proposes, with Approve / Reject."""

from __future__ import annotations

import re

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QPixmap, QTextOption
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from deskpilot.core.schemas import Step
from deskpilot.events import Decision, ShareProposed
from deskpilot.core.grammar import Gender
from deskpilot.ui.strings import Language, Translate, decision_words, translator

from deskpilot.ui.theme import px

from .bidi import text_direction

_MAX_TEXT = 80
PREVIEW_MAX_SIZE = QSize(320, 200)
#: What is left of the picture and of the box with the text where the screen is too low for all of them.
_LEAST_PICTURE, _LEAST_TEXT = 100, 48
_FULL_TEXT_HEIGHT = 116  # at most; then it scrolls
#: Width of a line in the box with the whole text, a little less than it really has.
_TEXT_WIDTH = 420
#: Characters that hide or reorder what stands around them.
_INVISIBLE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


def _clip(text: str) -> str:
    return text if len(text) <= _MAX_TEXT else text[: _MAX_TEXT - 1] + "…"


def _visible(text: str) -> str:
    """``text`` with characters that could disguise it written as their code."""
    return _INVISIBLE.sub(lambda found: f"<U+{ord(found[0]):04X}>", text)


def describe_action(step: Step) -> str:
    """Short human-readable description of a step's action."""
    a = step.action
    kind = a.type
    if kind in ("click", "double_click", "right_click"):
        return f"{kind} ({a.x}, {a.y})"
    if kind == "type":
        typed = f'type "{_clip(a.text or "")}"'
        if a.x is not None and a.y is not None:
            # A typed action with a target clicks the field first.
            return f"click ({a.x}, {a.y}) → {typed}"
        return typed
    if kind == "key":
        return f"key {a.keys or ''}".rstrip()
    if kind == "scroll":
        return f"scroll {a.direction or ''}".rstrip()
    if kind == "open_app":
        return f"open_app {a.app or ''}".rstrip()
    if kind == "press":
        return f"press [{a.element}]"
    if kind == "set_text":
        return f'set_text [{a.element}] "{_clip(a.text or "")}"'
    if kind in ("answer", "ask_user", "done") and a.text:
        return f'{kind} "{_clip(a.text)}"'
    return kind


class ActionPreview(QFrame):
    """Shows thought / action / decision. Hidden until an action is proposed."""

    def __init__(self, translate: Translate = translator("en"), parent: QWidget | None = None,
                 language: Language = "en", address: Gender = "f") -> None:
        super().__init__(parent)
        self._language = language
        self._address = address
        self._t = translate
        self.setObjectName("preview")
        self.thought_label = QLabel()
        self.action_label = QLabel()
        #: the whole text of a type/set_text step, when the line above only shows its start
        self.full_text = QPlainTextEdit()
        self.full_text.setObjectName("previewText")
        self.full_text.setReadOnly(True)
        self.full_text.hide()
        self.decision_label = QLabel()
        self.preview_image = QLabel()
        self._picture = QPixmap()  # in its full size
        self.preview_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_image.hide()
        self.thought_label.setObjectName("previewThought")
        self.action_label.setObjectName("previewAction")
        self.decision_label.setObjectName("previewDecision")
        for label in (self.thought_label, self.action_label, self.decision_label):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)  # window titles and the model's words are untrusted
        self.attach_box = QCheckBox(translate("attach"))
        self.attach_box.hide()

        self.approve_button = QPushButton(translate("approve"))
        self.approve_button.setObjectName("approve")
        self.reject_button = QPushButton(translate("reject"))
        self.reject_button.setObjectName("reject")
        self.set_approval_enabled(False)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.approve_button)
        buttons.addWidget(self.reject_button)
        buttons.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(6)
        layout.addWidget(self.thought_label)
        layout.addWidget(self.action_label)
        layout.addWidget(self.full_text)
        layout.addWidget(self.preview_image, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.decision_label)
        layout.addWidget(self.attach_box)
        layout.addLayout(buttons)
        self.hide()

    def show_proposal(
        self,
        step: Step,
        decision: Decision,
        reason: str,
        preview_png: bytes | None = None,
        target: str | None = None,
    ) -> None:
        """``target`` names the UI element of a press/set_text step (it has no crop)."""
        self.thought_label.setText(step.thought)
        self.thought_label.setLayoutDirection(text_direction(step.thought))
        if self._show_full_text(step):  # the line above it only says what happens to the text
            step = step.model_copy(update={"action": step.action.model_copy(update={"text": ""})})
        action = _visible(describe_action(step)).removesuffix(' ""')
        self.action_label.setText(f"{action} → {target}" if target else action)
        text = decision_words(decision.value, reason, self._language, self._address)
        self.decision_label.setText(text)
        self.decision_label.setLayoutDirection(text_direction(text))
        self._set_image(preview_png)
        self.attach_box.hide()
        self.approve_button.setText(self._t("approve"))
        self.reject_button.setText(self._t("reject"))
        self.show()

    def show_share(self, share: ShareProposed) -> None:
        """Ask before anything from the screen goes to an outside agent."""
        items = [self._t("share_question")]
        if share.characters:
            items.append(self._t("share_window", name=share.window, n=share.characters))
        if share.earlier:
            items.append(self._t("share_earlier", n=share.earlier))
        if share.folder:
            items.append(self._t("share_edit" if share.edits else "share_read", folder=share.folder))
        self.thought_label.setText(self._t("leaves"))
        self.action_label.setText(self._t("to", name=share.target))
        self.decision_label.setText("\n".join(items))
        self.decision_label.setLayoutDirection(self.layoutDirection())
        self.full_text.hide()
        self._set_image(None)
        self.attach_box.setVisible(share.can_attach_screen)
        self.attach_box.setChecked(share.attach_screen)
        self.approve_button.setText(self._t("share"))
        self.reject_button.setText(self._t("share_not"))
        self.show()

    def _show_full_text(self, step: Step) -> bool:
        """Nothing may be typed that the user could not read before approving it. True if shown."""
        text = step.action.text or ""
        cut = step.action.type in ("type", "set_text") and (len(text) > _MAX_TEXT or "\n" in text)
        self.full_text.setVisible(cut)
        if not cut:
            self.full_text.clear()
            return False
        shown = _visible(text)
        option = QTextOption(self.full_text.document().defaultTextOption())
        direction = text_direction(shown)
        side = Qt.AlignmentFlag.AlignRight if direction is Qt.LayoutDirection.RightToLeft else Qt.AlignmentFlag.AlignLeft
        option.setTextDirection(direction)
        option.setAlignment(side | Qt.AlignmentFlag.AlignAbsolute)
        self.full_text.setPlainText(shown)
        self.full_text.document().setDefaultTextOption(option)
        self.fit_text()
        return True

    def fit_text(self) -> None:
        """The box with the whole text is as high as its lines, and the picture has its usual size."""
        self._show_picture(PREVIEW_MAX_SIZE.height())
        self.full_text.ensurePolished()
        metrics = self.full_text.fontMetrics()
        area = metrics.boundingRect(QRect(0, 0, px(_TEXT_WIDTH), 10_000), int(Qt.TextFlag.TextWordWrap),
                                    self.full_text.toPlainText())
        self.full_text.setFixedHeight(min(px(_FULL_TEXT_HEIGHT), area.height() + metrics.lineSpacing() + 12))

    def give_way(self, pixels: int) -> None:
        """Become that much lower, as far as possible: the buttons have to stay on the screen."""
        if not self.preview_image.isHidden():
            before = self.preview_image.pixmap().height()
            self._show_picture(max(min(_LEAST_PICTURE, before), before - pixels))
            pixels -= before - self.preview_image.pixmap().height()
        if pixels > 0 and not self.full_text.isHidden():
            height = self.full_text.height()
            self.full_text.setFixedHeight(max(min(px(_LEAST_TEXT), height), height - pixels))

    def _show_picture(self, height: int) -> None:
        if self._picture.isNull():
            return
        room = QSize(PREVIEW_MAX_SIZE.width(), height)
        fits = self._picture.width() <= room.width() and self._picture.height() <= room.height()
        self.preview_image.setPixmap(self._picture if fits else self._picture.scaled(
            room, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def _set_image(self, png: bytes | None) -> None:
        """Show the click-target crop scaled to fit; hide the label if absent or corrupt."""
        pixmap = QPixmap()
        if not png or not pixmap.loadFromData(png) or pixmap.isNull():
            self._picture = QPixmap()
            self.preview_image.clear()
            self.preview_image.hide()
            return
        self._picture = pixmap
        self._show_picture(PREVIEW_MAX_SIZE.height())
        self.preview_image.show()

    def set_approval_enabled(self, enabled: bool) -> None:
        self.approve_button.setEnabled(enabled)
        self.reject_button.setEnabled(enabled)
