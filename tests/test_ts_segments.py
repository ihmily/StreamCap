from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from app.core.recording.stream_manager import LiveStreamRecorder


class SegmentSelectionTests(TestCase):
    def test_only_current_ts_segments_are_converted(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            template = root / "[live]_room_%03d.ts"
            segments = {root / "[live]_room_000.ts", root / "[live]_room_1000.ts"}
            for path in segments:
                path.touch()
            for name in (
                "._[live]_room_000.ts",
                "[live]_room_000.mp4",
                "[live]_room_other_000.ts",
                "[live]_room_01.ts",
                "l_room_002.ts",
            ):
                (root / name).touch()
            (root / "[live]_room_003.ts").mkdir()
            (root / "original").mkdir()
            (root / "original" / "[live]_room_001.ts").touch()

            selected = LiveStreamRecorder._ts_segments(str(template))
            assert {Path(path) for path in selected} == segments
