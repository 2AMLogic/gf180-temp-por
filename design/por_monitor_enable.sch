v {xschem version=3.4.7 file_version=1.2}
G {}
K {}
V {}
S {}
E {}
T {POR comparator enable} -650 -250 0 0 0.6 0.6 {}
T {BIAS_OK qualifies startup and re-release. While RESETn is high, keep the comparator sensing VDD.} -650 -200 0 0 0.35 0.35 {}
C {devices/iopin.sym} 0 -90 0 1 {name=p0 lab=VDD}
C {devices/iopin.sym} -160 390 0 1 {name=p1 lab=VSS}
C {devices/ipin.sym} -100 0 0 0 {name=p2 lab=BIAS_OK}
C {devices/ipin.sym} -100 120 0 0 {name=p3 lab=RESETn}
C {devices/opin.sym} 560 210 0 0 {name=p4 lab=CMP_EN}
C {symbols/pfet_03v3.sym} -20 0 0 0 {name=MPB
L=0.5u
W=2u
nf=1
m=1
model=pfet_03v3
spiceprefix=X}
N -40 0 -100 0 {}
N 0 0 60 0 {}
C {devices/lab_pin.sym} 60 0 0 0 {name=l2 lab=VDD}
C {symbols/pfet_03v3.sym} -20 120 0 0 {name=MPH
L=0.5u
W=2u
nf=1
m=1
model=pfet_03v3
spiceprefix=X}
N -40 120 -100 120 {}
N 0 120 60 120 {}
C {devices/lab_pin.sym} 60 120 0 0 {name=l4 lab=VDD}
C {symbols/nfet_03v3.sym} -180 300 0 0 {name=MNB
L=0.5u
W=1u
nf=1
m=1
model=nfet_03v3
spiceprefix=X}
N -200 300 -260 300 {}
C {devices/lab_pin.sym} -260 300 0 0 {name=l5 lab=BIAS_OK}
N -160 300 -100 300 {}
C {devices/lab_pin.sym} -100 300 0 0 {name=l6 lab=VSS}
C {symbols/nfet_03v3.sym} 140 300 0 0 {name=MNH
L=0.5u
W=1u
nf=1
m=1
model=nfet_03v3
spiceprefix=X}
N 120 300 60 300 {}
C {devices/lab_pin.sym} 60 300 0 0 {name=l7 lab=RESETn}
N 160 300 220 300 {}
C {devices/lab_pin.sym} 220 300 0 0 {name=l8 lab=VSS}
C {symbols/pfet_03v3.sym} 480 120 0 0 {name=MPE
L=0.5u
W=2u
nf=1
m=1
model=pfet_03v3
spiceprefix=X}
N 460 120 400 120 {}
C {devices/lab_pin.sym} 400 120 0 0 {name=l9 lab=ENB}
N 500 120 560 120 {}
C {devices/lab_pin.sym} 560 120 0 0 {name=l10 lab=VDD}
C {symbols/nfet_03v3.sym} 480 300 0 0 {name=MNE
L=0.5u
W=1u
nf=1
m=1
model=nfet_03v3
spiceprefix=X}
N 460 300 400 300 {}
C {devices/lab_pin.sym} 400 300 0 0 {name=l11 lab=ENB}
N 500 300 560 300 {}
C {devices/lab_pin.sym} 560 300 0 0 {name=l12 lab=VSS}
N 0 -90 0 -30 {}
N 0 30 0 90 {}
N 0 150 0 210 {}
C {devices/lab_pin.sym} 0 210 0 0 {name=l14 lab=ENB}
N -160 210 0 210 {}
N 0 210 160 210 {}
N -160 210 -160 270 {}
N -160 330 -160 390 {}
N 160 210 160 270 {}
N 160 330 160 390 {}
C {devices/lab_pin.sym} 160 390 0 0 {name=l16 lab=VSS}
N 500 210 500 270 {}
N 500 330 500 390 {}
C {devices/lab_pin.sym} 500 390 0 0 {name=l17 lab=VSS}
N 500 60 500 90 {}
C {devices/lab_pin.sym} 500 60 0 0 {name=l18 lab=VDD}
N 500 150 500 210 {}
N 500 210 560 210 {}
