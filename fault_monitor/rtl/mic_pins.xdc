# MAX9814 -> XADC analog pair VAUX15 (header P4 pins 10 / 9) - same pins and wiring as ouroboros_6g/mic_test
# (divider 3.3k / 2.2k + 4.7 nF between OUT and P4-10; VAUXN15 to ground).
set_property -dict { PACKAGE_PIN H22 IOSTANDARD LVCMOS33 } [get_ports vauxp15]
set_property -dict { PACKAGE_PIN G22 IOSTANDARD LVCMOS33 } [get_ports vauxn15]
