v {xschem version=3.4.7 file_version=1.2}
G {}
K {}
V {}
S {}
E {}
T {por_top -- power-on-reset only (top level, no temperature sensor)} -500 -320 0 0 0.5 0.5 {}
T {Reset-only variant of temp_por_top (issue #835, part of #834):
the three shared analog cells and the reset-only comparator enable.

Pinout (three pads):
  VDD, VSS  supply pair, 3.3 V nominal +/-10%, gf180mcu 3.3 V core
            device flavor (nfet_03v3 / pfet_03v3)          -- DR-001
  RESETn    active-low, push-pull reset output             -- DR-004

No PTAT or CTAT pad: the cell that drives them is not here.
No trim, config or programming pins, as on temp_por_top (DR-003).

Hierarchy:
  xbias  bias_core         shared bias / reference
  xcmp   por_comparator    threshold comparator + hysteresis
  xpor   por_output_chain  deglitch, pulse, output stage
  xen    por_monitor_enable   keep sensing a falling rail after release

Internal nets, named as in temp_por_top so a testbench can probe either:
  IBIAS    bias_core to por_comparator and por_output_chain. DR-010 asks
           for one always-on diode on this net; XMBD inside
           por_output_chain is that device, so the contract is kept.
           With no temp_core, nothing joins the net when RESETn releases.
  VREF     absolute reference for the comparator
  BIAS_OK  qualifies each reset release (DR-005 step 5)
  CMP_EN   BIAS_OK or RESETn, drives the comparator enable
  POR_RAW  raw comparator decision into the output chain

See design/por_top.md.} -500 -290 0 0 0.3 0.3 {}
N -500 -100 -440 -100 {lab=VDD}
N -500 -40 -440 -40 {lab=VSS}
C {devices/iopin.sym} -500 -100 0 1 {name=p_vdd lab=VDD}
C {devices/iopin.sym} -500 -40 0 1 {name=p_vss lab=VSS}
C {devices/opin.sym} 700 0 0 0 {name=p_resetn lab=RESETn}
C {bias_core.sym} -200 0 0 0 {name=xbias}
C {por_comparator.sym} 200 0 0 0 {name=xcmp}
C {por_output_chain.sym} 600 0 0 0 {name=xpor}
C {devices/lab_pin.sym} -300 -20 0 0 {name=l_bias_vdd sig_type=std_logic lab=VDD}
C {devices/lab_pin.sym} -300 20 0 0 {name=l_bias_vss sig_type=std_logic lab=VSS}
C {devices/lab_pin.sym} -100 -20 0 1 {name=l_bias_ibias sig_type=std_logic lab=IBIAS}
C {devices/lab_pin.sym} -100 0 0 1 {name=l_bias_vref sig_type=std_logic lab=VREF}
C {devices/lab_pin.sym} -100 20 0 1 {name=l_bias_ok sig_type=std_logic lab=BIAS_OK}
C {devices/lab_pin.sym} 100 -40 0 0 {name=l_cmp_vdd sig_type=std_logic lab=VDD}
C {devices/lab_pin.sym} 100 -20 0 0 {name=l_cmp_vss sig_type=std_logic lab=VSS}
C {devices/lab_pin.sym} 100 0 0 0 {name=l_cmp_ibias sig_type=std_logic lab=IBIAS}
C {devices/lab_pin.sym} 100 20 0 0 {name=l_cmp_vref sig_type=std_logic lab=VREF}
C {devices/lab_pin.sym} 100 40 0 0 {name=l_cmp_en sig_type=std_logic lab=CMP_EN}
C {devices/lab_pin.sym} 300 0 0 1 {name=l_cmp_raw sig_type=std_logic lab=POR_RAW}
C {devices/lab_pin.sym} 500 -30 0 0 {name=l_por_vdd sig_type=std_logic lab=VDD}
C {devices/lab_pin.sym} 500 -10 0 0 {name=l_por_vss sig_type=std_logic lab=VSS}
C {devices/lab_pin.sym} 500 10 0 0 {name=l_por_ibias sig_type=std_logic lab=IBIAS}
C {devices/lab_pin.sym} 500 30 0 0 {name=l_por_raw sig_type=std_logic lab=POR_RAW}
C {por_monitor_enable.sym} 200 200 0 0 {name=xen}
C {devices/lab_pin.sym} 100 170 0 0 {name=l_en_0 sig_type=std_logic lab=VDD}
C {devices/lab_pin.sym} 100 190 0 0 {name=l_en_1 sig_type=std_logic lab=VSS}
C {devices/lab_pin.sym} 100 210 0 0 {name=l_en_2 sig_type=std_logic lab=BIAS_OK}
C {devices/lab_pin.sym} 100 230 0 0 {name=l_en_3 sig_type=std_logic lab=RESETn}
C {devices/lab_pin.sym} 300 200 0 1 {name=l_en_out sig_type=std_logic lab=CMP_EN}
