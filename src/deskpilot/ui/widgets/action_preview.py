"""Panel that previews the action the agent proposes, with Approve / Reject."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from deskpilot.core.schemas import Step
from deskpilot.events import Decision, ShareProposed
from deskpilot.ui.strings import Translate, translator

from .bidi import text_direction

_MAX_TEXT = 80
PREVIEW_MAX_SIZE = QSize(320, 200)


def _clip(text: str) -> str:
    return text if len(text) <= _MAX_TEXT else text[: _MAX_TEXT - 1] + "…"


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

    def __init__(self, translate: Translate = translator("en"), parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._t = translate
        self.setObjectName("preview")
        self.thought_label = QLabel()
        self.action_label = QLabel()
        self.decision_label = QLabel()
        self.preview_image = QLabel()
        self.preview_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview_image.hide()
        self.action_label.setObjectName("previewAction")
        self.decision_label.setObjectName("previewDecision")
        for label in (self.thought_label, self.action_label, self.decision_label):
            label.setWordWrap(True)
        for label in (self.action_label, self.decision_label):
            label.setTextFormat(Qt.TextFormat.PlainText)  # window titles are untrusted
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
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)
        layout.addWidget(self.thought_label)
        layout.addWidget(self.action_label)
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
        action = describe_action(step)
        self.action_label.setText(f"{action} → {target}" if target else action)
        text = f"{decision.value}: {reason}" if reason else decision.value
        self.decision_label.setText(text)
        self.decision_label.setLayoutDirection(text_direction(reason))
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
        self._set_image(None)
        self.attach_box.setVisible(share.can_attach_screen)
        self.attach_box.setChecked(share.attach_screen)
        self.approve_button.setText(self._t("share"))
        self.reject_button.setText(self._t("share_not"))
        self.show()

    def _set_image(self, png: bytes | None) -> None:
        """Show the click-target crop scaled to fit; hide the label if absent or corrupt."""
        pixmap = QPixmap()
        if not png or not pixmap.loadFromData(png) or pixmap.isNull():
            self.preview_image.clear()
            self.preview_image.hide()
            return
        if pixmap.width() > PREVIEW_MAX_SIZE.width() or pixmap.height() > PREVIEW_MAX_SIZE.height():
            pixmap = pixmap.scaled(
                PREVIEW_MAX_SIZE,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        self.preview_image.setPixmap(pixmap)
        self.preview_image.show()

    def set_approval_enabled(self, enabled: bool) -> None:
        self.approve_button.setEnabled(enabled)
        self.reject_button.setEnabled(enabled)
