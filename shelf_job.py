"""Save prepared renders and reuse verified favorites without re-encoding them."""
from contextlib import suppress
from pathlib import Path
import tempfile

import capacity
import delivery
import media
import panel
from session import Job, explain


def protect_export(library, target):
    """Check both the user's chosen directory and the destination resolved by delivery."""
    try:
        chosen = target.directory / target.path.name
        inside = delivery.within_folder(target.path, library.root, chosen)
    except (OSError, RuntimeError) as exc:
        raise ValueError('無法核對另存位置，請重新選擇資料夾。') from exc
    if inside:
        raise ValueError('不能另存到收藏庫內，請選擇其他資料夾。')


class ShelfJob(Job):
    def __init__(self, kind, *args):
        super().__init__(kind, *args)
        self.entry = args[1] if kind in ('shelf_send', 'shelf_export') else None
        self.output_digest = None
        self.light_track = None
        self.output_bytes = 0

    def run(self):
        try:
            self._check_cancelled()
            if self.task == 'favorite':
                result = self._favorite(*self.args)
            elif self.task in ('shelf_send', 'shelf_export'):
                result = self._reuse(*self.args)
            else:
                raise ValueError('無法辨識收藏操作。')
            self.result.emit(result)
        except panel.NoSpace as exc:
            self.device_error = False
            self.no_space = True
            self.measured.emit(exc.space + panel.RESERVE)
            self.error.emit(str(exc))
        except media.Cancelled as exc:
            self.device_error = False
            self.error.emit(str(exc))
        except Exception as exc:
            if isinstance(exc, OSError) and not self.device_error:
                self.error.emit('無法讀寫收藏成品，請檢查檔案權限及可用空間。')
            else:
                self.error.emit(explain(exc))

    def _check_cancelled(self):
        if self.cancelled.is_set():
            raise media.Cancelled()

    def _favorite(self, items, cache, library, name, pinned=False):
        out = cache.prepare(items, self.progress.emit, self.cancelled.is_set,
                            rate=self.rate, review_digest=self.review_digest)
        self._check_cancelled()
        self.output_digest = cache.single_check if len(items) == 1 else cache.check
        self.output_bytes = out.stat().st_size
        self.frame_counts = cache.frame_counts
        frames = 0
        if out.suffix.lower() == '.mp4':
            if len(self.frame_counts) != len(items) or min(self.frame_counts) < 1:
                raise ValueError('無法核對成品的影片長度，請重新試看。')
            frames = sum(self.frame_counts)
        self.entry, created = library.add(out, self.output_digest, name, frames, self.progress.emit,
                                          self.cancelled.is_set, self.commit, pinned=pinned)
        return self.entry, created

    def _reuse(self, library, entry, target=None):
        if self.task == 'shelf_export':
            protect_export(library, target)
        with tempfile.TemporaryDirectory(prefix='LumaShelf-', ignore_cleanup_errors=True) as tmp:
            # snapshot verifies the original and this private copy against the entry's SHA-256.
            out = library.snapshot(entry, Path(tmp), self.progress.emit, self.cancelled.is_set)
            self._check_cancelled()
            self.output_digest = bytes.fromhex(entry.digest)
            self.output_bytes = out.stat().st_size
            if self.output_bytes != entry.size or out.suffix.lower() != entry.suffix:
                raise ValueError('收藏成品已變動，請重新收藏。')
            if self.task == 'shelf_send':
                result = self._send(out)
                # Retain only this verified private snapshot, never the user's
                # original or the entire trial editor. No second file copy.
                try:
                    owner = tempfile.TemporaryDirectory(prefix='LumaLight-', ignore_cleanup_errors=True)
                    path = out.rename(Path(owner.name) / ('source' + entry.suffix))
                    self.light_track = path, owner
                except OSError:
                    # Lighting is optional and must not interrupt a successful cast.
                    pass
                return result

            def publish():
                protect_export(library, target)
                self.commit()
                protect_export(library, target)

            protect_export(library, target)
            return delivery.write(target, out, self.output_digest, self.progress.emit,
                                  self.cancelled.is_set, publish)

    def _send(self, out):
        self._check_cancelled()
        self.device_error = True
        device = panel.Panel()
        try:
            self.commit()
            self.progress.emit(f'正在傳送並核對收藏成品　{capacity.size(self.output_bytes)}')
            name = device.upload(out)
            if hasattr(device, 'remaining'):
                self.measured.emit(device.remaining + panel.RESERVE)
            self.device_error = False
            if (getattr(device, 'digest', None) != self.entry.digest
                    or name != 'lp' + self.entry.digest[:20] + self.entry.suffix):
                raise ValueError('傳送的成品與收藏不符，未切換面板。')
            return device, name
        except Exception:
            with suppress(Exception):
                device.close()
            raise
