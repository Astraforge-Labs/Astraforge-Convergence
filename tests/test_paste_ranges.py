# SPDX-License-Identifier: AGPL-3.0-only
"""Exercise the composer range bookkeeping in Node when available."""

import shutil
import subprocess
import unittest
from pathlib import Path


class PasteRangesTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node is not installed")
    def test_paste_ranges_survive_edits_and_unicode(self):
        source = (Path(__file__).resolve().parents[1] / "astraforge/web/js/paste.js").read_text(encoding="utf-8")
        script = (
            source
            + """
import assert from 'node:assert/strict';
assert.deepEqual(replaceRanges([],6,6,5,true), [[6,11]]);
assert.deepEqual(editedRanges('close PAY-1','please close PAY-1',[[6,11]],0,0,'insertText'),[[13,18]]);
assert.deepEqual(editedRanges('close PAY-1','close PAY-2',[[6,11]],10,11,'insertText'),[[6,10]]);
assert.deepEqual(editedRanges('close PAY-1','close PAY-1',[[6,11]],0,0,'historyUndo'), [[6,11]]);
assert.deepEqual(editedRanges('close PAY-1','delete PAY-1',[[6,11]],0,5,'historyUndo'),[[0,12]]);
assert.deepEqual(toWire('😀 close PAY-1',[[9,14]]), [[8,13]]);
assert.deepEqual(toDOM('😀 close PAY-1',[[8,13]]), [[9,14]]);
class Box extends EventTarget {
  value = 'close '; selectionStart = 6; selectionEnd = 6;
  setRangeText(value,a,b) { this.value=this.value.slice(0,a)+value+this.value.slice(b); }
}
const box = new Box(); let saved;
trackPaste(box, [], ranges => { saved=ranges; });
const paste = new Event('paste',{cancelable:true});
Object.defineProperty(paste,'clipboardData',{value:{files:[],getData:()=> 'PAY-1'}});
box.dispatchEvent(paste);
assert.equal(box.value,'close PAY-1');
assert.deepEqual(saved,[[6,11]]);
"""
        )
        subprocess.run(["node", "--input-type=module"], input=script, encoding="utf-8", check=True, timeout=10)
