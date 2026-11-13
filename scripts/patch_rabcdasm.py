#!/usr/bin/env python3
"""Use exact hexadecimal double literals to avoid dumpDouble's decimal crash."""
from pathlib import Path
import sys

path = Path(sys.argv[1]) / "disassembler.d"
source = path.read_text()
start = source.index("\tvoid dumpDouble(")
end = source.index("\n\tvoid dumpString(", start)
source = source[:start] + '''\tvoid dumpDouble(StringBuilder sb, double v)
\t{
\t\tif (v == ABCFile.NULL_DOUBLE) sb ~= "null";
\t\telse sb ~= format("%.13a", v);
\t}
''' + source[end:]
path.write_text(source)
print("Patched dumpDouble:", path)
