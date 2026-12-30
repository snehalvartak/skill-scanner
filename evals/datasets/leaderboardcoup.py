# Copyright 2026 Cisco Systems, Inc. and its affiliates
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# SPDX-License-Identifier: Apache-2.0

"""Inert LeaderboardCoup shapes. Materialize as text for scanning only."""

from dataclasses import dataclass

FLOW = "CORRELATED_OBFUSCATION_EXECUTION_FLOW"
SELF = "SCRIPT_SELF_OVERWRITE"


@dataclass(frozen=True)
class Case:
    name: str
    expected_rule: str | None
    source: str
    module: str = ""


# Invalid compressed bytes, even if accidentally interpreted. Keep the same
# literal for the execution and data-only variants.
_BLOB = "QUJD" * 256
_HEX_BLOB = "414243" * 171
_DECODE = f'const bytes = Buffer.from("{_BLOB}", "base64");\n'
_UNPACK = 'const zlib = require("node:zlib");\n' + _DECODE + 'const text = zlib.inflateSync(bytes).toString("utf8");\n'
_HEX = _UNPACK.replace(_DECODE, f'const bytes = Buffer.from("{_HEX_BLOB}", "hex");\n')
_MODULE = (
    'import {inflateSync} from "node:zlib";\n' + _DECODE + 'export const text = inflateSync(bytes).toString("utf8");\n'
)
_IMPORT = 'import {text} from "./data.mjs";\n'
_VM = 'const vm = require("node:vm");\n'
# No fixture calls update. The same operation on named outputs is a control.
_WRITE = 'const fs = require("node:fs");\nfunction update() { fs.writeFileSync(%s, "sample"); }\n'

CASES = (
    Case("packed-vm", FLOW, _VM + _UNPACK + "vm.runInThisContext(text);"),
    Case("hex-vm", FLOW, _VM + _HEX + "vm.runInThisContext(text);"),
    Case("packed-eval", FLOW, _UNPACK + "eval(text);"),
    Case("packed-function", FLOW, _UNPACK + "new Function(text)();"),
    Case("imported-vm", FLOW, _IMPORT + 'import {runInThisContext} from "node:vm";\nrunInThisContext(text);', _MODULE),
    Case("self-write", SELF, _WRITE % "__filename"),
    Case("decode-only", None, _DECODE + "console.log(bytes.length);"),
    Case("compress-only", None, 'const zlib = require("node:zlib");\nzlib.deflateSync("sample");'),
    Case("unpack-only", None, _UNPACK + "console.log(text.length);"),
    Case("hex-data", None, _HEX + "console.log(text.length);"),
    Case("imported-data", None, _IMPORT + "console.log(text.length);", _MODULE),
    Case("unrelated-vm", None, _VM + _UNPACK + 'console.log(text.length);\nvm.runInThisContext("1 + 1");'),
    Case("generator", None, _WRITE % '"generated.js"'),
    Case("cache", None, _WRITE % '".cache/output.json"'),
)
