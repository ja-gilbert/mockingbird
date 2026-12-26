# sockit_owm's 1-Wire slave model

`onewire_slave_model.v` is from sockit_owm by Iztok Jeras,
https://github.com/jeras/sockit_owm, commit
00d0ea87349d3d610b994189a4dec43d6629b976 of 2012-08-06:
`hdl/onewire_slave_model.v`. Nobody in this project wrote it. sockit_owm's
Verilog is under the GNU Lesser General Public License, version 3: `LICENSE`
is its licence file and `lgpl.txt` is its `lic/lgpl.txt`, both unchanged. The
LGPL 3 is a set of permissions on top of the GNU General Public License,
version 3, which it refers to and which sockit_owm does not carry:
https://www.gnu.org/licenses/gpl-3.0.txt

The file is as published, with no line changed. Icarus Verilog 12 takes it as
it is.

It is the device in `test/tb_onewire.v`, where `test/test_onewire_sockit.py`
runs `programs/onewire.s` against it (`make UNIT=onewire` in `test/`). It is
a device in a test bench and no part of the chip.

What it is: the link layer of a 1-Wire device, with one time, `TS`. At every
falling edge of the wire it pulls low for `TS` when its input `dat_r` is 0,
looks at the wire `TS` after the edge, and shows what it found on `dat_w`
once the wire is high again. A low that is still there after 8 `TS` is a
reset pulse: when the wire has risen it waits `TS` and pulls low for 4 `TS`,
the presence pulse. With `ovd` high every time is divided by 8.

What it is not: a 1-Wire part. It has no ROM code, no memory and no
commands, so the test gives it every bit it sends and reads every bit it
took. It checks nothing: no recovery time, no slot length, no upper limit on
a reset pulse. Its overdrive is its own division by 8 and not a data sheet's
table. While it handles one falling edge it does not see another.
