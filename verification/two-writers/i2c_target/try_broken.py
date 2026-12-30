# Written by Claude, as the second writer of this program; see ../README.md.
# From the next line on the file is as that writer delivered it.
"""Does the bench notice a broken program? Each edit must make try_all.py fail."""
import subprocess, sys, tempfile, pathlib, shutil
src = open('second.s').read()
edits = [('CRC ONES [15]', 'CRC ONES'), ('JMP X!=Y, idle ', 'JMP X!=Y, idle'.replace('idle', 'hold') + ' '),
         ('MOV Y, X  ', 'NOP       '), ('PUSH [15]', 'PUSH NOBLOCK [15]'), ('JMP X!=Y, out           ; START', 'NOP ; START'),
         ('CRC SHIFT [5]', 'CRC SHIFT'), ('JMP X--, idle', 'NOP')]
for a, b in edits:
    assert src.count(a) == 1, a
    d = pathlib.Path('broken_tmp'); d.mkdir()
    try:
        for f in ('try_all.py', 'try_bus.py'): shutil.copy(f, d)
        shutil.copytree('mockingbird', d / 'mockingbird'); (d / 'second.s').write_text(src.replace(a, b))
        try: r = subprocess.run([sys.executable, 'try_all.py'], cwd=d, capture_output=True, text=True, timeout=240)
        except subprocess.TimeoutExpired: print('caught (hang)', a); continue
        print('caught' if r.returncode else 'MISSED', repr(a), '->', repr(b), (r.stderr.strip().splitlines() or [''])[-1][:90])
    finally: shutil.rmtree(d)
