; I2C bit pump
; Host commands: 0 = STOP, 1-8 = SHIFT, 9 = START
; Open drain: direction 1 pulls low, 0 releases

.pin SDA 8
.pin SCL 9
.cfg SHIFT 0
.cfg CLKDIV 36

init:  
       SETP PIN SDA, 0
       SETP PIN SCL, 0
       SETP DIR SDA, 0
       SETP DIR SCL, 0
command:
       PULL
       MOV X, OSR
       JMP X--, nonzero
       JMP stop
nonzero:
       SET Y, 8
       JMP X!=Y, shift
start:
       SETP DIR SDA, 0
       SETP DIR SCL, 0
       WAIT PIN SCL, 1 [6]
       SETP DIR SDA, 1 [5]
       SETP DIR SCL, 1
       JMP command
stop:
       SETP DIR SDA, 1
       SETP DIR SCL, 0
       WAIT PIN SCL, 1 [5]
       SETP DIR SDA, 0
       JMP command
shift:
       PULL
       MOV OSR, ~OSR
bit:
       OUT DIR SDA,  1 [4]
       SETP DIR SCL, 0
       WAIT PIN SCL, 1 [4]
       IN PIN SDA,   1
       SETP DIR SCL, 1
       JMP X--, bit
       PUSH
       JMP command
