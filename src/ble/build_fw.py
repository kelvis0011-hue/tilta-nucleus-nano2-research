import pathlib, subprocess, sys, json, shutil

TC = pathlib.Path(r'<PROJECT_ROOT>\tilta-nano2-patch\tools\jl-tc\C$\JL\pi32\bin')
HERE = pathlib.Path(__file__).resolve().parent
WORK = pathlib.Path(r'<WORK_DIR>\sb')
WORK.mkdir(parents=True, exist_ok=True)

DEFSYMS = {
    'printf': 0x02001a08,
    'client_operation_send': 0x02002db2,
    'bt_ble_scan_enable': 0x02002e46,
    'ble_client_module_enable': 0x0203d748,
    'ble_module_enable': 0x0203d7d6,
    'get_ble_work_state': 0x02002e3a,
    'key_event_handler': 0x020489a2,
    'orig_ui_timer_30ms': 0x0204a8a2,
    'os_time_dly': 0x03c07a7a,
}

VARIANTS = {
    # name: (base XIP address, output suffix)
    'normal': (0x0269229C, ''),        # appended at end of decoded image (file 0x69229c)
    'cave':   (0x02570374, '_cave'),   # inside F_GB2312.PIX data (file 0x570374), no resize
}

def run(args, okfail=False):
    r = subprocess.run(args, capture_output=True, text=True, errors='replace')
    out = (r.stdout or '') + (r.stderr or '')
    if r.returncode != 0 and not okfail:
        print('CMD FAIL', args[0], r.returncode)
        print(out[:4000])
        sys.exit(1)
    return out

def build_variant(name, base):
    suffix = VARIANTS[name][1]
    src = WORK / 'sony_ble_fw.c'
    obj = WORK / ('sony_ble_fw%s.o' % suffix)
    elf = WORK / ('sony_ble_fw%s.elf' % suffix)
    binf = WORK / ('sony_ble_fw%s.bin' % suffix)
    ld = WORK / ('sony_fw%s.ld' % suffix)
    ld.write_text('''ENTRY(sony_key_event)
SECTIONS {
  . = 0x%08x;
  .text : { *(.text*) *(.rodata*) *(.rodata.*) }
  .bss 0x042fab24 (NOLOAD) : { *(.bss*) *(COMMON) *(.data*) }
  /DISCARD/ : { *(.comment) *(.note*) *(.llvm_addrsig) *(.ARM*) }
}
''' % base)
    cflags = ['-target', 'pi32v2', '-mcpu=r3', '-Oz', '-mllvm', '-pi32v2-large-program=true',
              '-ffreestanding', '-fno-builtin', '-fno-stack-protector', '-w',
              '-c', str(src), '-o', str(obj)]
    run([str(TC / 'clang.exe')] + cflags)
    ldargs = [str(TC / 'pi32v2-ld.exe'), '-T', str(ld)]
    for k, v in DEFSYMS.items():
        ldargs += ['--defsym', '%s=0x%x' % (k, v)]
    ldargs += ['-o', str(elf), str(obj)]
    run(ldargs)
    nm = run([str(TC / 'llvm-nm.exe'), '-n', str(elf), '--defined-only'])
    run([str(TC / 'llvm-objcopy.exe'), '-O', 'binary', '-j', '.text', str(elf), str(binf)])
    b = binf.read_bytes()
    syms = {}
    for ln in nm.splitlines():
        parts = ln.split()
        if len(parts) >= 3:
            try:
                syms[parts[2]] = int(parts[0], 16)
            except ValueError:
                pass
    (HERE / ('sony_ble_fw%s_syms.json' % suffix)).write_text(json.dumps(syms, indent=1))
    shutil.copyfile(binf, HERE / ('sony_ble_fw%s.bin' % suffix))
    shutil.copyfile(elf, HERE / ('sony_ble_fw%s.elf' % suffix))
    print('variant', name, 'base 0x%08x' % base, 'size', len(b), 'syms:', {k: hex(v) for k, v in syms.items() if k.startswith('sony') or k.startswith('.GJT')})

def main():
    shutil.copyfile(HERE / 'sony_ble_fw.c', WORK / 'sony_ble_fw.c')
    which = sys.argv[1:] or ['normal', 'cave']
    for v in which:
        build_variant(v, VARIANTS[v][0])

if __name__ == '__main__':
    main()
