"""Frame display, playback, and the QC phase banner / lock."""
from __future__ import annotations

import cv2
from pathlib import Path

from PySide6 import QtGui
from PySide6.QtCore import Qt
from ..core import LABEL_COLOR, detect_overlaps, expand_segments


class PlaybackMixin:
    """Frame display, playback, and the QC phase banner / lock. (Annotator mixin.)"""

    # ---------- frame display / playback ----------
    def _capture_path(self):
        """The video file the current capture was opened from, or None."""
        if self.review_mode:
            return self.review_video_path
        if 0 <= self.loaded_idx < len(self.videos):
            return self.videos[self.loaded_idx]
        return None

    def _retry_decode(self, i):
        """Reopen the file once and try the frame again.

        A single failed read is not proof the frame is bad. A cloud-synced file (iCloud,
        OneDrive) can fail a read of a region it has not materialized yet and succeed
        moments later, a network share can hiccup, and a capture that has served
        thousands of seeks in a long session can go stale. Without this, one transient
        failure permanently walls off the rest of the video: playback stops there and
        every later frame is unreachable, so the tail can never be annotated."""
        path = self._capture_path()
        if path is None or not Path(path).exists():
            return False, None
        try:
            self.cap.release()
            self.cap = cv2.VideoCapture(str(path))
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            ok, fr = self.cap.read()
        except Exception:
            return False, None
        if ok:
            self.status.showMessage(f"frame {i}: recovered after reopening {Path(path).name}")
            self._log(f"decode retry: frame {i} recovered by reopening the video")
        return ok, fr

    def show_frame(self, i) -> bool:
        if self.cap is None or self.nframes == 0:
            return False
        i = max(0, min(self.nframes - 1, int(i)))
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, i)
        ok, fr = self.cap.read()
        if not ok:
            ok, fr = self._retry_decode(i)      # one read failure is not proof the frame is bad
        if not ok:
            # Don't move the position indicators onto a frame we couldn't decode
            # (end-of-stream / corrupt GOP) — that would mislabel any mark taken here.
            self.status.showMessage(f"frame {i} unavailable (end of stream or corrupt)")
            return False
        rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)
        h, w, _ = rgb.shape
        img = QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format_RGB888)
        pix = QtGui.QPixmap.fromImage(img).scaled(
            self.view.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.view.setPixmap(pix)
        self.cur = i
        t = i / self.fps if self.fps else 0
        self.frame_lbl.setText(f"{i} / {self.nframes}   ({t:5.1f}s)")   # index / total (matches stats)
        self.slider.blockSignals(True); self.slider.setValue(i); self.slider.blockSignals(False)
        self._set_tl_state()
        self._update_banner()
        self._sync_note_field()
        return True

    def seek(self, i):
        self.show_frame(i)

    def toggle_play(self):
        self._toggle_play(+1)          # forward (Play ▶ button; flips direction while reversing)

    def toggle_play_reverse(self):
        self._toggle_play(-1)          # reverse (◀ Play button; flips direction while playing forward)

    def play_pause(self):
        """Space: pause whatever is playing, regardless of direction; when nothing is
        playing, start forward playback. (The Play buttons keep their flip-direction
        behaviour — only Space is an unconditional pause.)"""
        if self.timer.isActive():
            self._stop_play()
        else:
            self._toggle_play(+1)

    def _toggle_play(self, direction):
        if self.cap is None:
            return
        if self.timer.isActive() and self._play_dir == direction:
            self._stop_play()          # pressing the button of the active direction pauses
            return
        self._play_dir = direction     # start, or flip direction while already playing
        if not self.timer.isActive():
            self.timer.start(max(15, int(1000 / max(1, self.fps))))
        self._update_play_buttons(playing=True)

    def _stop_play(self):
        self.timer.stop()
        self._update_play_buttons(playing=False)

    def _update_play_buttons(self, playing):
        pause = "⏸︎ Pause"   # VS15 keeps the pause glyph text-style (not emoji) on macOS
        self.b_play.setText(pause if (playing and self._play_dir > 0) else "Play ▶")
        self.b_rev.setText(pause if (playing and self._play_dir < 0) else "◀ Play")

    def _tick(self):
        nxt = self.cur + self._play_dir * self.step_box.value()
        if nxt < 0 or nxt >= self.nframes or not self.show_frame(nxt):
            self._stop_play()          # reached start/end of stream, or a decode failure

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.cap is not None:
            self.show_frame(self.cur)
        self._update_banner()

    # ---------- phase banner (QC) ----------
    def _toggle_banner(self, _on):
        self._update_banner()

    def _toggle_lock(self, locked):
        self._apply_timeline_editable()
        self.status.showMessage("Annotations locked — drag-edit off (clicking still seeks)"
                                if locked else "Annotations unlocked — drag a segment edge/body to edit")

    def _apply_timeline_editable(self):
        # editable only when editing is allowed (annotation, or unlocked review) and NOT locked
        editable = self._can_edit() and (not self.lock_chk.isChecked())
        self.timeline.editable = editable
        self.tracks.editable = editable

    def _phase_at(self, i) -> str:
        """Phase covering frame i; last match in start-sorted order wins (== expand_segments)."""
        lab = ""
        for s, e, l, *_ in self.segments:
            if s <= i <= e:
                lab = l
        return lab

    def _update_overlap_banner(self):
        """Keep a standing warning on screen while the loaded labels still contain
        cross-phase overlaps — so a known problem cannot look like a clean file after the
        export dialog is dismissed. Independent of the phase-banner checkbox."""
        # A multi-video CSV concatenates every video's runs into one frame space, so spans
        # from different videos "intersect" — never report those as overlaps.
        meaningless = self.review_mode and self.review_schema == "frames_multi"
        n = 0 if (self.cap is None or not self.segments or meaningless) \
            else len(detect_overlaps(self.segments))
        if not n:
            self.overlap_banner.hide()
            return
        self.overlap_banner.setText(
            f"⚠  {n} cross-phase overlap{'s' if n != 1 else ''} in these labels — "
            "fix with Edit spans… (the export resolves them arbitrarily)")
        self.overlap_banner.setStyleSheet("background:rgba(178,59,59,225);color:white;font-weight:bold;"
                                          "font-size:12px;padding:4px;border-radius:5px;")
        top = 44 if (self.banner_chk.isChecked() and self.banner.isVisible()) else 8
        self.overlap_banner.setGeometry(8, top, max(0, self.view.width() - 16), 30)
        self.overlap_banner.show()
        self.overlap_banner.raise_()

    def _update_banner(self):
        if self.cap is None or not self.banner_chk.isChecked():
            self.banner.hide()
            self._update_overlap_banner()
            return
        lab = self._phase_at(self.cur)
        if lab:
            color = LABEL_COLOR.get(lab, "#333333")
            self.banner.setText(f"▶  {lab}")
            self.banner.setStyleSheet(f"background:{color};color:white;font-weight:bold;"
                                      f"font-size:15px;padding:5px;border-radius:5px;")
        else:
            self.banner.setText("—  unlabeled  —")
            self.banner.setStyleSheet("background:rgba(16,36,43,210);color:#dfe7ea;font-weight:bold;"
                                      "font-size:15px;padding:5px;border-radius:5px;")
        self.banner.setGeometry(8, 8, max(0, self.view.width() - 16), 32)
        self.banner.show()
        self.banner.raise_()
        self._update_overlap_banner()      # sits under the phase banner when both are up
