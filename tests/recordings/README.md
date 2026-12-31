# Recordings of real devices, and one of a generator

Lines that a logic analyzer recorded, for tests whose input nobody on this
project made: 37 recordings, 36 of real devices and one, stress.sr, of LIN
frames that a generator made. Five of the 36 are one STM32 board at five
settings of its UART. Claude picked the files and wrote this page; see
docs/ai-use.md.

They come byte for byte from
[sigrok-dumps](https://github.com/sigrokproject/sigrok-dumps/tree/0ad13477abc959d37fc9a5acbd23901c371c9c76),
the example recordings of the sigrok project, at commit
0ad13477abc959d37fc9a5acbd23901c371c9c76. Most of its folders have a README
that says which logic analyzer was used and how it was connected.

**License: public domain, all 37 files.** The
[README of sigrok-dumps](https://github.com/sigrokproject/sigrok-dumps/blob/0ad13477abc959d37fc9a5acbd23901c371c9c76/README)
says under "Copyright and license":

> Unless noted otherwise, all dump files are hereby released into the public
> domain by their authors.

For these files nothing is noted otherwise: no README in the folder of a file,
or in a folder above it, has a word on license or copyright. The second table
names the text for each file.

They are kept here and not fetched when a test runs: they are 37 files with
276 kB together, and a check that has to pass before a merge should not
depend on another server. mockingbird/recording.py reads them,
tests/test_recording.py checks the reader against sigrok and the files against
the first table, tests/test_recorded_devices.py plays them into the programs on
the model, and test/test_recordings_chip.py plays a short part of four of them
into the RTL. The two of a PS/2 keyboard have tests of their own:
tests/test_ps2_inhibit.py plays them into both PS/2 receivers on the model and
test/test_ps2_inhibit_chip.py the first key into the RTL.

| file | bytes | sha256 |
|---|---|---|
| 1mhz_all_85.sr | 720 | cbacb89936b9b4d08f2ba790b187b1c40e44c3dc826ff63c9912d564363d909a |
| 24aa025uid_seqrndread17_pagewrite17_seqrndread17.sr | 2736 | 4219fdd0f9e5d1612d33b4828af16e351c42c4c499370d5b64b931f969699b46 |
| SENT2010_03p0us_6dn_pp_nsp_A6.sr | 2966 | 4784de3fbaedf4f3ab427f9348494e6604361150d98e0300168753db4fa38259 |
| ad5258_read_32_write_255_read_255.sr | 646 | 0916086face9a1cda3e51ea95c88cb12a0031642799ddad7cb78954699dfe01b |
| ad5258_read_once_bug_stop.sr | 537 | 97bf91663bd019533db33735e50b72ec13a69375b3d808e81183fd8fc7291e20 |
| am2301_500khz.sr | 2626 | b4f0cb84aaa1e96a8d47402a88b803c7dd7be20cda00b8b4a70abac4daa9ec29 |
| am2302_1mhz.sr | 613 | f24950cd025fd9930473e528766e1df58cd2620de8f3429756b949454777175e |
| am2322_1mhz.sr | 611 | 29891f7779a11ce17c0147479c5d4dfe7e8e90d707d2523634af231bb58af392 |
| apple_power_brick.sr | 8291 | 8a07a984332f948542fb1e3b3722f074cd6b4d03f36d2a456da6c121c6d27b33 |
| dht11_100khz.sr | 1060 | 5d9c714d4922d95079339ab2cbad6eccccb2f1f5948a9e83b90ca4b216e06f16 |
| ds3231_ex1.sr | 943 | 2d0ed0927c1e3b6c072e7dfb1650cd0976cd265ce275c65d272fe85a758234dd |
| flowmeter_graph_tool.sr | 3736 | c1a16633e2744e71fe81a844dd87dcb595c6e7d4535645ff556adef973e0a806 |
| gpmq8005a-nexus5.sr | 20911 | 066d92c27a36b7521229ef5c688e9b668e47508e7e3fcc55e421f288e38ba75f |
| hello_world_8e1_115200.sr | 616 | a23cc4286c6f4c58b0ee2ad62b60e0e29a8ab5eaa5dae1a9abc5ffb3be146c35 |
| hello_world_8n1_115200.sr | 567 | e72b96efdb30ef33e1a7a2a4e1bd814cd47d5474b67a1d5adb68d4c5ad47ab24 |
| hello_world_8n1_460800.sr | 608 | 3bfc3a8a2939b9d3a51985f987fc46a3a36ecdfac89330fb4e7530332ca4b135 |
| hello_world_8n1_921600.sr | 566 | e0c7e2212d49a263875d779a5292fc9e7d53ff252591fab58614f89254099e97 |
| hello_world_8n1_9600.sr | 705 | b87f1f632ce0684a79e0391c860f8b55c78ce952d3ea10eaede41e8a7ffdf8ea |
| logitech_rx250_wiggle.sr | 10189 | a1eec9c4d7e8890555f31e44f1a0a32f5c9af4ef793500147773a60d3386771b |
| maplin_l95ar_three_a.sr | 545 | 62a7a385c6f86c5bd214cd38ccc27a276993314506be559d04fa9c90d725a443 |
| max7219_4x_cascaded_chips.sr | 4358 | 83fdb8fdc8de75fddde02f0aea2762a1943a94d8f07a9429bd773f7570cd432b |
| mcp2515dm-bm-125kbits_bus_load_25percent.sr | 12638 | 0e7e80c7d9e65cdead5f19edb39075a9e3bd252d6db588b01a12c7944d593386 |
| midi_key1.sr | 2578 | 9fee395e1c7a40567fd893a4bbbcd8a348c27dc471f02a82c88f4fe41d76f75a |
| mtk3339_8n1_9600.sr | 5442 | 561343ebf500406aabb2d2f3c801a22eaf0a975fe859771b06005619e5e6643a |
| noname-samsung5.sr | 48484 | 934f788f1b34e3339f23e75fc575ef4f1cb359e2ea3236d6e6e8c3ac4573590e |
| pca9571_sequence.sr | 971 | 4b5fba7d0913692c8eed8bd05a7def762c98296c5ebb740cd6db4cd86b5a4c10 |
| ps2_keyboard_asdfgh.sr | 63263 | c9e4b997b30a410ce51129e44b448aff0af788e19c25f7ee85358e67a3314ac3 |
| ps2_keyboard_asdfgh_no_inhibit.sr | 50237 | abd21bdf68f9199e5c07cbf0cca46147a8563bceab2ea6ef3a3ca6cfbcbea168 |
| rako_rsrdali_query_ballast.sr | 848 | 64d1dabfd9717524eeb1d51f9e9c09d1130b7e6f84a1fb8ca8965ed17b22dce7 |
| regia_0.sr | 2585 | 7e7d5f173869a62d8942992bff8b2871f623a9dde28b295fd0f4ce1e16a8dc85 |
| samsung_syncmaster203b.sr | 1030 | 4bc8721fbc2ecfd0201ad8031985fc8d3592b20d100b8ec0fd9c10bdda6063d6 |
| sl-814_uart_run.sr | 3477 | c1ecbf19ee82bb20d6173fa97bb498f42a423e29763d68b9f1699aafd46880f4 |
| ssi32_bananapi_loop_test.sr | 1756 | 89f1cfc2f46f1ac664aba76171dc94477eec35df476a2f808dcddd60df224e84 |
| stress.sr | 9502 | 6a6bb78a02dfb0a67cc82a4c9ba9eadeea202f705182b19c46d5ede3bc6bd6ae |
| unknown_ceiling_light.sr | 1555 | 9c97d76fb7acde84e778a56d28833c686381db93d616449587464e2f902019ca |
| vcr_philips_0082_button_standby_hold.sr | 5297 | 54c1921aa9b865062daa0672189cb73170d2ca3749d92f6dc92d028cd14ceb2d |
| wiegand-8a640910.sr | 1427 | a7cedb8dbfbf520d8072ff08d829b7b51c9caf3568fc9b608f8b67987b25af83 |

What each one is, its folder in sigrok-dumps, who added it there, the text that
puts it into the public domain, and the program that it is played into:

| file | recorded | folder | added by | license | program |
|---|---|---|---|---|---|
| hello_world_8n1_9600 | an STM32 board that sends "Hello World!" at 9600 baud | uart/hello_world/8n1 | Uwe Hermann, 2011 | public domain, README of sigrok-dumps | uart_rx |
| hello_world_8n1_115200 | the same at 115200 baud | uart/hello_world/8n1 | Uwe Hermann, 2011 | public domain, README of sigrok-dumps | uart_rx |
| hello_world_8n1_460800 | the same at 460800 baud | uart/hello_world/8n1 | Uwe Hermann, 2011 | public domain, README of sigrok-dumps | uart_rx, uart_rx_fast |
| hello_world_8n1_921600 | the same at 921600 baud | uart/hello_world/8n1 | Uwe Hermann, 2011 | public domain, README of sigrok-dumps | uart_rx, uart_rx_fast |
| hello_world_8e1_115200 | the same at 115200 baud with even parity | uart/hello_world/8e1 | Uwe Hermann, 2011 | public domain, README of sigrok-dumps | uart_rx_parity |
| sl-814_uart_run | a sound level meter, Tondaj SL-814, and the PC that reads it | uart/tondaj_sl-814 | Uwe Hermann, 2012 | public domain, README of sigrok-dumps | uart_rx_parity |
| midi_key1 | the MIDI output of a Rock Band 3 keyboard | uart/midi/rockband_wireless_keyboard_wii | Uwe Hermann, 2013 | public domain, README of sigrok-dumps | uart_rx |
| mtk3339_8n1_9600 | a GPS receiver, MTK3339 | uart/gps/mtk3339 | Matt Ranostay, 2013 | public domain, README of sigrok-dumps | uart_rx |
| flowmeter_graph_tool | a flow meter on Modbus RTU; the folder has no description of it | uart/modbus_rtu/flowmeter | Uwe Hermann, 2019 | public domain, README of sigrok-dumps; the folder has none | uart_rx |
| stress | LIN frames at a changing load, made by a generator, not by a car | uart/lin/lin_generated | coon, 2018 | public domain, README of sigrok-dumps | lin_listen |
| 1mhz_all_85 | a USB interface for DMX512, ten channels at 85 | dmx512/dmx4all_mini_usb_dmx | Uwe Hermann, 2016 | public domain, README of sigrok-dumps | dmx512_rx |
| regia_0 | a lighting console, SGM Regia 256, all channels at 0 | dmx512/sgm | Gabse, 2019 | public domain, README of sigrok-dumps | dmx512_rx |
| mcp2515dm-bm-125kbits_bus_load_25percent | a CAN demo board of Microchip at 125 kbit/s | can/microchip_mcp2515dm-bm | Uwe Hermann, 2012 | public domain, README of sigrok-dumps | can_rx |
| logitech_rx250_wiggle | a Logitech RX250 mouse, moved | usb/hid/mouse/logitech_rx250 | Uwe Hermann, 2012 | public domain, README of sigrok-dumps | usb_rx |
| apple_power_brick | a MacBook and its power supply on the CC wire of USB-C | usb_power_delivery/macbook_2015 | Vincent Palatin, 2015 | public domain, README of sigrok-dumps | bmc_rx |
| wiegand-8a640910 | a 13.56 MHz card reader and the card 8a640910 | wiegand/36bit | Sean Burford, 2016 | public domain, README of sigrok-dumps | wiegand_rx |
| unknown_ceiling_light | the infrared remote of a ceiling light, NEC | ir/nec/extended | Gerhard Sittig, 2020 | public domain, README of sigrok-dumps | ir_nec_rx |
| vcr_philips_0082_button_standby_hold | a universal remote as a Philips video recorder's, standby held, RC-5; no description | ir/rc-5/hama_8in1 | Uwe Hermann, 2014 | public domain, README of sigrok-dumps; the folder has none | rc5_rx |
| ps2_keyboard_asdfgh | a PS/2 keyboard on a PC mainboard, the keys A, S, D, F, G and H; after each byte the PC holds the clock low | ps2/keyboard | Uwe Hermann, 2016 | public domain, README of sigrok-dumps | ps2_rx, ps2_rx_parity, ps2_rx_timeout |
| ps2_keyboard_asdfgh_no_inhibit | the same keys on a host that only listens | ps2/keyboard | Maik Merten, 2019 | public domain, README of sigrok-dumps | ps2_rx, ps2_rx_parity, ps2_rx_timeout |
| maplin_l95ar_three_a | the radio remote of a mains socket, a PT2262 | rc/pt2262/maplin_l95ar | steversig, 2018 | public domain, README of sigrok-dumps | capture |
| SENT2010_03p0us_6dn_pp_nsp_A6 | a motor's position sensor on SENT | sent | Nie Guangze, 2020 | public domain, README of sigrok-dumps | capture |
| am2302_1mhz | a humidity sensor, AM2302 | am230x/am2302 | Johannes Römer, 2014 | public domain, README of sigrok-dumps | dht22 |
| am2322_1mhz | the AM2322, below 0 degrees | am230x/am2322 | Johannes Römer, 2015 | public domain, README of sigrok-dumps | dht22 |
| am2301_500khz | the AM2301, two readings | am230x/am2301 | Uwe Hermann, 2014 | public domain, README of sigrok-dumps | dht22 |
| dht11_100khz | the DHT11, three readings | am230x/dht11 | Uwe Hermann, 2014 | public domain, README of sigrok-dumps | dht22 |
| rako_rsrdali_query_ballast | a DALI controller of Rako and a ballast that answers | dali/rako_rsrdali | Jeremy Swanson, 2017 | public domain, README of sigrok-dumps | dali_query |
| max7219_4x_cascaded_chips | an Arduino that writes to four MAX7219 display drivers | spi/max7219 | Sebski123, 2020 | public domain, README of sigrok-dumps | spi_target |
| ssi32_bananapi_loop_test | a Banana Pi, SPI at 1 MHz, its output wired to its input | spi/ssi32 | Oleksij Rempel, 2016 | public domain, README of sigrok-dumps | spi_target |
| ad5258_read_32_write_255_read_255 | a digital potentiometer, AD5258 | i2c/potentiometer/analog_devices_ad5258 | Uwe Hermann, 2017 | public domain, README of sigrok-dumps | i2c_target |
| 24aa025uid_seqrndread17_pagewrite17_seqrndread17 | an EEPROM, 24AA025UID; no description | i2c/eeprom_24xx/microchip_24aa025uid | Uwe Hermann, 2014 | public domain, README of sigrok-dumps; the folder has none | i2c_target |
| pca9571_sequence | a port expander, PCA9571 | i2c/nxp_pca9571 | Mickael Bosch, 2019 | public domain, README of sigrok-dumps | i2c_target |
| ds3231_ex1 | a clock, DS3231, read and set | i2c/rtc_dallas_ds3231 | Gerhard Sittig, 2020 | public domain, README of sigrok-dumps | i2c_target |
| samsung_syncmaster203b | a monitor that tells a PC what it is, EDID | i2c/edid | Bert Vermeulen, 2012 | public domain, README of sigrok-dumps | i2c_target |
| ad5258_read_once_bug_stop | the AD5258, with a clock pulse after a STOP | i2c/potentiometer/analog_devices_ad5258 | Uwe Hermann, 2017 | public domain, README of sigrok-dumps | i2c_target |
| gpmq8005a-nexus5 | a Nexus 5 on a Qi charging pad | qi/gpmq8005a-nexus5 | Andrew Soknacki, 2015 | public domain, README of sigrok-dumps | bmc_rx |
| noname-samsung5 | a Qi receiver without a name for a Samsung phone | qi/noname-samsung5 | Josef Gajdusek, 2015 | public domain, README of sigrok-dumps | bmc_rx |

## Left out, and why

Many more recordings of sigrok-dumps were played into the programs. These are
not here:

- **I2C, 10 of 100 small recordings.** In six the device was busy and did not
  acknowledge its address, which programs/i2c_target.s always does. In four the
  controller ends a read with an acknowledge and a STOP; the program's header
  gives that as a limit. The other 90 agree with sigrok in every byte.
- **USB Power Delivery, recorded with a usb-c-grok.** Falling edges come 300 to
  460 ns later than rising ones, so that a high half bit is up to 667 ns too
  long. programs/bmc_rx.s takes 500, as its header says.
- **CAN on a boat, nmea2000.** Two samples a bit: an edge can be half a bit off.
- **SPI flash chips.** Their clock is faster than programs/spi_target.s takes.
- **The devices of programs that make the clock themselves,** as swd.s, jtag.s,
  mdio_controller.s, onewire.s or gamepad.s: a recorded device answers the clock
  of the recording and not the program's.
