import os
import tempfile

import pytest

from .conftest import skip_if_not_de


pytestmark = [
    pytest.mark.integration,
]


@skip_if_not_de("kde")
class TestKDEScreenshot:
    def test_screenshot_creates_file(self, run_cmd):
        with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
            result = run_cmd(f"spectacle -b -n -o {tmp.name}")
            assert result.returncode == 0
            assert os.path.exists(tmp.name), "screenshot file was not created"

    def test_screenshot_file_not_empty(self, run_cmd):
        with tempfile.NamedTemporaryFile(suffix=".png") as tmp:
            run_cmd(f"spectacle -b -n -o {tmp.name}")
            assert os.path.getsize(tmp.name) > 0, "screenshot file is empty"
