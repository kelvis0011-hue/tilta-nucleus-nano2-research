ENTRY(sony_key_event)
SECTIONS {
  . = 0x0269229c;
  .text : { *(.text*) *(.rodata*) *(.rodata.*) }
  .bss 0x042fab24 (NOLOAD) : { *(.bss*) *(COMMON) *(.data*) }
  /DISCARD/ : { *(.comment) *(.note*) *(.llvm_addrsig) *(.ARM*) }
}
