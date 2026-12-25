# MIT License
#
# Copyright (c) 2026 Jonathan Prieto-Cubides
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

import os
import re
from itertools import count


def safe(s):
    """Drop control chars (ESC, C1, ...) from remote text before it reaches the terminal."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f]", "", str(s))


def safe_name(name, md5):
    """Server-chosen filename -> plain basename: no dirs, no dotfiles, no control chars, bounded length."""
    name = safe(os.path.basename(name.replace("\\", "/"))).strip().lstrip(".")
    stem, ext = os.path.splitext(name)
    stem, ext = stem.encode()[:180].decode("utf-8", "ignore").strip(), ext[:10]
    return (stem or md5) + ext


def publish_download(temporary, outdir, name, md5):
    """Claim the destination and publish the verified file in one operation."""
    stem, ext = os.path.splitext(name)
    for index in count():
        if index == 0:
            basename = name
        elif index == 1:
            basename = f"{stem} ({md5[:8]}){ext}"
        else:
            basename = f"{stem} ({md5[:8]}-{index}){ext}"
        destination = os.path.join(outdir, basename)
        try:
            os.link(temporary, destination)
        except FileExistsError:
            continue
        return destination
