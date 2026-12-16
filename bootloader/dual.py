"""SM-X710 boot v4 payload layout. No device I/O or partition writes."""
import gzip
import re
import zlib
import ctypes as ct
import hashlib
from pathlib import Path
import struct
import subprocess

HERE = Path(__file__).resolve().parent
INIT = HERE.parent / 'initramfs'
DT = 0x180000
RD = 0x2cc0000
LINUX = 0x2e00000
FINAL = 0x600000
BLOCK_END = 0x2000000
MEM_MIN, MEM_END = 0xa8000000, 0xb01ff000
PINS = {
    'Image': 'af4bbe0333ca07bf37b6100815961eaf035a7765bb475a92d148918b752a320c',
    'sm8550-samsung-gts9wifi.dtb': '879da92b2a2103ee7e30a13f46436f7031521b85179e3ba1e56fdcc2542adb69',
    'initramfs.img': '581d4099b82a68323bc90861e4606bfb3c526bef08f602ab0185026f76c9457c',
    'cmdline.txt': 'f3d3a1050c22fd00e64d7fee30595d4a1a99123c40348783134038c3ffb535c5',
}
BUSYBOX = '52151e7f322f926b64049cdaa1410dc3ea6485525e0624b05813791c219ae933'
CARD_FILE = HERE.parent / '.tf-uuid'

def card_uuid():
    if not CARD_FILE.is_file():
        raise ValueError("Set the TF ext4 UUID in .tf-uuid (see README.md)")
    raw = CARD_FILE.read_text(encoding='ascii').strip().lower()
    check(re.fullmatch(r'[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', raw),
          'Invalid TF ext4 UUID in .tf-uuid')
    return raw.replace('-', '')


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


TOUCH_SHA = '5d10bf284d534543044bfd36222bedcbc463ba2dad1048a367bf4f43a5b58696'
USERNS_DIR = HERE.parent/'out/userns-7.3.7'
USERNS_IMAGE_SHA = 'faed7dd2bd41e258096aa073cdb63f8de731d7710e8e0259fc7d0592b2de7db8'
USERNS_TOUCH_SHA = '57e44ec33c6d400bf791930f05357c4ee3593a89a88f14a4c108ab0a5e706d81'
LINUX_R1_DIR = HERE.parent/'out/linux-7.3.7-r1'
LINUX_R1_IMAGE_SHA = '8bfd9ca8c9939edbc64903d4abf0feeb03c0624fd40e0da7dc0a094df63d6985'
LINUX_R2_DIR = HERE.parent/'out/linux-7.3.7-r2'
LINUX_R2_IMAGE_SHA = '155166df60cf74c3b7b76d486d808b697cb6f6e2d07ccfde41f9a687f15be99e'
LINUX_R2_DTB_SHA = 'b8d31c5c5c7e7a546873887cd905b93a3a46014bcdba5415143d92df335e8e16'
LINUX_R3_DIR = HERE.parent/'out/linux-7.3.7-r3'
LINUX_R3_IMAGE_SHA = '8999d76f49ee22c5088b59e50b937c58b9df017e4998f70ba3d512cf44ccdb96'
LINUX_R3_DTB_SHA = 'b8d31c5c5c7e7a546873887cd905b93a3a46014bcdba5415143d92df335e8e16'
LINUX_R4_DIR = HERE.parent/'out/linux-7.3.7-r4'
LINUX_R4_IMAGE_SHA = '2d25851a2b7b10b46c3d8ad9c7e3d7ac1863ad903d5bd62c4560a80247d3bd84'
LINUX_R4_DTB_SHA = 'b8d31c5c5c7e7a546873887cd905b93a3a46014bcdba5415143d92df335e8e16'

def init_script(touch, uuid):
    script = (INIT/'tf-init.sh').read_text()
    check(script.count('expected=@TF_UUID@') == 1 and re.fullmatch('[0-9a-f]{32}', uuid),
          'Invalid TF UUID binding')
    script = script.replace('@TF_UUID@', uuid)
    if touch:
        marker = 'for dir in dev proc sys run; do'
        check(script.count(marker)==1, 'Missing pre-handoff hook')
        script = script.replace(marker, (INIT/'tf-touch.sh').read_text()+'\n'+marker)
    return script.encode()

def initramfs(tmp, archive, touch=False, userns=False, busybox=None):
    if busybox is None:
        cpio = subprocess.check_output(['lz4', '-dc'], input=archive)
        bb = subprocess.check_output(['cpio', '-i', '--quiet', '--to-stdout', 'bin/busybox'],
                                     input=cpio, cwd=tmp)
    else:
        bb = busybox.read_bytes()
    check(sha(bb) == BUSYBOX, 'Unexpected ARM64 BusyBox')
    exe = tmp / 'busybox'
    exe.write_bytes(bb)
    exe.chmod(0o700)
    uuid = card_uuid()
    script = init_script(touch, uuid)
    check(b'expected=' + uuid.encode() + b'\n' in script, 'Card binding mismatch')
    qemu = ['qemu-aarch64', str(exe)]
    applets = subprocess.check_output(qemu + ['--list'], text=True).split()
    if touch:
        check('insmod' in applets, 'BusyBox lacks insmod')
        root = USERNS_DIR if userns else HERE.parent/'out/touch-7.3.7'
        module = (root/'fts1ba90a.ko').read_bytes()
        check(sha(module)==(USERNS_TOUCH_SHA if userns else TOUCH_SHA),
              'Unexpected touchscreen driver')
    check(set('sh mount sync sleep reboot od dd tr timeout uname switch_root'.split())
          <= set(applets), 'BusyBox applet missing')
    subprocess.run(qemu + ['sh', '-n'], input=script, check=True)
    # Exercise the same UUID reader on a synthetic superblock without
    # mounting anything. qemu-user cannot exec ARM subprocesses on all hosts.
    test = tmp / 'superblock'
    test.write_bytes(bytes(1128) + bytes.fromhex(uuid))
    for args in (['dd', 'if='+str(test), 'bs=1', 'skip=1128', 'count=16'],
                 ['od', '-An', '-v', '-tx1'], ['tr', '-d', '[:space:]']):
        data = subprocess.check_output(qemu + args, input=b'' if args[0]=='dd' else data,
                                       stderr=subprocess.DEVNULL)
    check(data.decode() == uuid, 'BusyBox UUID decoding failed')
    buf = bytearray()
    def add(ino, name, mode, contents=b'', major=0, minor=0):
        fields = [ino,mode,0,0,1,0,len(contents),0,0,major,minor,len(name)+1,0]
        buf.extend(b'070701' + b''.join(b'%08x' % x for x in fields))
        buf.extend(name.encode()+b'\0')
        buf.extend(bytes(-len(buf)%4))
        buf.extend(contents)
        buf.extend(bytes(-len(buf)%4))
    for i, name in enumerate(('bin','dev','sys','proc','run','newroot'),1):
        add(i,name,0o40755)
    add(7,'dev/console',0o20600,major=5,minor=1)
    add(8,'bin/busybox',0o100755,bb)
    add(9,'init',0o100755,script)
    if touch:
        add(10,'fts1ba90a.ko',0o100644,module)
    add(11 if touch else 10,'TRAILER!!!',0)
    if touch:
        check(subprocess.check_output(['cpio','-i','--quiet','--to-stdout','fts1ba90a.ko'],
                                      input=buf,cwd=tmp)==module, 'Bad touch module')
    check(subprocess.check_output(['cpio','-i','--quiet','--to-stdout','init'],
                                  input=buf,cwd=tmp) == script, 'Bad initramfs')
    return gzip.compress(bytes(buf), compresslevel=9, mtime=0)


def get(dt, node, prop, kind='s'):
    return subprocess.check_output(['fdtget','-t',kind,dt,node,prop],text=True).strip()


def put(dt, node, prop, *values, kind='s'):
    subprocess.run(['fdtput','-t',kind,dt,node,prop,*values],check=True)


def pack_image(raw):
    # Keep the raw entry, header and primary_entry available to the probe.
    # Compress only the region whose decoded bytes fit below the source.
    lib = ct.CDLL('liblz4.so.1')
    block = raw[4096:BLOCK_END]
    buf = ct.create_string_buffer(lib.LZ4_compressBound(len(block)))
    n = lib.LZ4_compress_HC(block,buf,len(block),len(buf),9)
    check(0<n<len(block), 'LZ4 compression failed')
    expanded = ct.create_string_buffer(len(block))
    check(lib.LZ4_decompress_safe(buf,expanded,n,len(block))==len(block)
          and expanded.raw==block, 'LZ4 reference decoder mismatch')
    packed = raw[:4096]+buf.raw[:n]+bytes(-n%4096)+raw[BLOCK_END:]
    saved = len(raw)-len(packed)
    check(0 < saved < LINUX-FINAL and FINAL+BLOCK_END <= RD and
          FINAL-(LINUX-RD)-0x1ff000 >= 0x200000 and FINAL%0x200000==0 and
          len(raw)>BLOCK_END, 'Unsafe LZ4 placement')
    return packed,n


class Dual:
    def __init__(self,tmp,bundle,android,touch=False,compact=False,userns=False,timed=False,word=False,icache=False,linux_r1=False,linux_r2=False,linux_r3=False,linux_r4=False,linux_r4_lp=False,*,busybox=None):
        self.word = word
        self.icache = icache
        self.linux_r1 = linux_r1
        self.linux_r2 = linux_r2
        self.linux_r3 = linux_r3
        self.linux_r4 = linux_r4
        self.linux_r4_lp = linux_r4_lp
        check(not icache or word,'I-cache mode needs word LZ4 desktop')
        check(not word or (compact and timed and userns),'Word decoder needs timed compressed desktop')
        if busybox is not None:
            check(linux_r4 or linux_r4_lp, 'Standalone BusyBox requires Stage 4')
            inputs = {'cmdline.txt': (INIT/'cmdline.txt').read_bytes()}
        else:
            inputs = {k:(bundle/k).read_bytes() for k in PINS}
            self.image = inputs['Image']
            dtb_bytes = inputs['sm8550-samsung-gts9wifi.dtb']
        for k,v in inputs.items():
            check(sha(v)==PINS[k], 'Unverified Linux bundle member: '+k)
        if linux_r4 or linux_r4_lp:
            check(compact and timed and word and icache, 'Stage 4 Linux requires compact I-cache LZ4 layout')
            self.image = (LINUX_R4_DIR/'Image').read_bytes()
            check(sha(self.image)==LINUX_R4_IMAGE_SHA,'Unexpected Stage 4 Linux Image')
            dtb_bytes = (LINUX_R4_DIR/'sm8550-samsung-gts9wifi.dtb').read_bytes()
            check(sha(dtb_bytes)==LINUX_R4_DTB_SHA,'Unexpected Stage 4 Linux DTB')
            start = self.image.index(b'IKCFG_ST\x1f\x8b')+8
            config = gzip.decompress(self.image[start:self.image.index(b'IKCFG_ED', start)])
            lines = set(config.splitlines())
            for req in (b'CONFIG_USER_NS=y', b'CONFIG_TOUCHSCREEN_FTS1BA90A=y',
                        b'CONFIG_TOUCHSCREEN_WACOM_WEZ01=y', b'CONFIG_NF_TABLES_IPV4=y',
                        b'CONFIG_NFT_COMPAT=y', b'CONFIG_NFT_MASQ=y',
                        b'CONFIG_QCOM_SPMI_ADC5_GEN3=y', b'CONFIG_BATTERY_SM5714=y',
                        b'CONFIG_CHARGER_SM5440_DIRECT=y', b'CONFIG_TYPEC_SM5714=y',
                        b'CONFIG_TYPEC_MUX_PS5169=y', b'CONFIG_TYPEC_MUX_GPIO_SBU=y',
                        b'CONFIG_TYPEC_DP_ALTMODE=y', b'CONFIG_QCOM_APR=y',
                        b'CONFIG_SND_SOC_QDSP6=y', b'CONFIG_SND_SOC_SC8280XP=y',
                        b'CONFIG_SND_SOC_CS35L45_I2C=y', b'CONFIG_SND_SOC_WM_ADSP=y',
                        b'CONFIG_SND_SOC_LPASS_VA_MACRO=y', b'CONFIG_PINCTRL_SM8550_LPASS_LPI=y',
                        b'CONFIG_GPIO_SHARED_PROXY=y', b'CONFIG_SM_VIDEOCC_8550=y',
                        b'CONFIG_SM_CAMCC_8550=y', b'CONFIG_I2C_QCOM_CCI=y',
                        b'CONFIG_VIDEO_QCOM_IRIS=y', b'CONFIG_VIDEO_QCOM_CAMSS=y',
                        b'CONFIG_VIDEO_HI1337_GTS9U=y', b'CONFIG_VIDEO_DW9808_VCM=y'):
                check(req in lines, 'Missing Stage 4 config: '+req.decode())
            check(config==(LINUX_R4_DIR/'config').read_bytes(),'Stage 4 configuration mismatch')
        elif linux_r3:
            check(compact and timed and word and icache, 'Stage 3 Linux requires compact I-cache LZ4 layout')
            self.image = (LINUX_R3_DIR/'Image').read_bytes()
            check(sha(self.image)==LINUX_R3_IMAGE_SHA,'Unexpected Stage 3 Linux Image')
            dtb_bytes = (LINUX_R3_DIR/'sm8550-samsung-gts9wifi.dtb').read_bytes()
            check(sha(dtb_bytes)==LINUX_R3_DTB_SHA,'Unexpected Stage 3 Linux DTB')
            start = self.image.index(b'IKCFG_ST\x1f\x8b')+8
            config = gzip.decompress(self.image[start:self.image.index(b'IKCFG_ED', start)])
            lines = set(config.splitlines())
            for req in (b'CONFIG_USER_NS=y', b'CONFIG_TOUCHSCREEN_FTS1BA90A=y',
                        b'CONFIG_TOUCHSCREEN_WACOM_WEZ01=y', b'CONFIG_NF_TABLES_IPV4=y',
                        b'CONFIG_NFT_COMPAT=y', b'CONFIG_NFT_MASQ=y',
                        b'CONFIG_QCOM_SPMI_ADC5_GEN3=y', b'CONFIG_BATTERY_SM5714=y',
                        b'CONFIG_CHARGER_SM5440_DIRECT=y', b'CONFIG_TYPEC_SM5714=y',
                        b'CONFIG_TYPEC_MUX_PS5169=y', b'CONFIG_TYPEC_MUX_GPIO_SBU=y',
                        b'CONFIG_TYPEC_DP_ALTMODE=y', b'CONFIG_QCOM_APR=y',
                        b'CONFIG_SND_SOC_QDSP6=y', b'CONFIG_SND_SOC_SC8280XP=y',
                        b'CONFIG_SND_SOC_CS35L45_I2C=y', b'CONFIG_SND_SOC_WM_ADSP=y',
                        b'CONFIG_SND_SOC_LPASS_VA_MACRO=y', b'CONFIG_PINCTRL_SM8550_LPASS_LPI=y',
                        b'CONFIG_GPIO_SHARED_PROXY=y'):
                check(req in lines, 'Missing Stage 3 config: '+req.decode())
            check(config==(LINUX_R3_DIR/'config').read_bytes(),'Stage 3 configuration mismatch')
        elif linux_r2:
            check(compact and timed and word and icache, 'Stage 2 Linux requires compact I-cache LZ4 layout')
            self.image = (LINUX_R2_DIR/'Image').read_bytes()
            check(sha(self.image)==LINUX_R2_IMAGE_SHA,'Unexpected Stage 2 Linux Image')
            dtb_bytes = (LINUX_R2_DIR/'sm8550-samsung-gts9wifi.dtb').read_bytes()
            check(sha(dtb_bytes)==LINUX_R2_DTB_SHA,'Unexpected Stage 2 Linux DTB')
            start = self.image.index(b'IKCFG_ST\x1f\x8b')+8
            config = gzip.decompress(self.image[start:self.image.index(b'IKCFG_ED', start)])
            lines = set(config.splitlines())
            for req in (b'CONFIG_USER_NS=y', b'CONFIG_TOUCHSCREEN_FTS1BA90A=y',
                        b'CONFIG_TOUCHSCREEN_WACOM_WEZ01=y', b'CONFIG_NF_TABLES_IPV4=y',
                        b'CONFIG_NFT_COMPAT=y', b'CONFIG_NFT_MASQ=y',
                        b'CONFIG_QCOM_SPMI_ADC5_GEN3=y', b'CONFIG_BATTERY_SM5714=y',
                        b'CONFIG_CHARGER_SM5440_DIRECT=y', b'CONFIG_TYPEC_SM5714=y',
                        b'CONFIG_TYPEC_MUX_PS5169=y', b'CONFIG_TYPEC_MUX_GPIO_SBU=y',
                        b'CONFIG_TYPEC_DP_ALTMODE=y'):
                check(req in lines, 'Missing Stage 2 config: '+req.decode())
            check(config==(LINUX_R2_DIR/'config').read_bytes(),'Stage 2 configuration mismatch')
        elif linux_r1:
            check(compact and timed and word and icache, 'Stage 1 Linux requires compact I-cache LZ4 layout')
            self.image = (LINUX_R1_DIR/'Image').read_bytes()
            check(sha(self.image)==LINUX_R1_IMAGE_SHA,'Unexpected Stage 1 Linux Image')
            start = self.image.index(b'IKCFG_ST\x1f\x8b')+8
            config = gzip.decompress(self.image[start:self.image.index(b'IKCFG_ED', start)])
            lines = set(config.splitlines())
            for req in (b'CONFIG_USER_NS=y', b'CONFIG_TOUCHSCREEN_FTS1BA90A=y',
                        b'CONFIG_TOUCHSCREEN_WACOM_WEZ01=y', b'CONFIG_NF_TABLES_IPV4=y',
                        b'CONFIG_NFT_COMPAT=y', b'CONFIG_NFT_MASQ=y'):
                check(req in lines, 'Missing Stage 1 config: '+req.decode())
            check(config==(LINUX_R1_DIR/'config').read_bytes(),'Stage 1 configuration mismatch')
        elif userns:
            check(touch and (compact or timed), 'Desktop kernel needs paired touch and supported layout')
            self.image = (USERNS_DIR/'Image').read_bytes()
            check(sha(self.image)==USERNS_IMAGE_SHA,'Unexpected desktop Image')
            start = self.image.index(b'IKCFG_ST\x1f\x8b')+8
            config = gzip.decompress(self.image[start:self.image.index(b'IKCFG_ED', start)])
            check(b'CONFIG_USER_NS=y' in config.splitlines()
                  and config==(USERNS_DIR/'config').read_bytes(),'Desktop configuration mismatch')
        offset, size, flags = struct.unpack_from('<3Q',self.image,8)
        check(self.image[56:60]==b'ARMd' and offset==0 and flags==10 and
              size>=len(self.image), 'Unexpected mainline Image')
        self.runtime = LINUX+size
        self.extra = 0
        self.saved = 0
        self.stored = self.image
        if compact:
            self.stored,self.packed_bytes = pack_image(self.image)
            self.saved = len(self.image)-len(self.stored)
            self.extra = LINUX-FINAL
            # Reserve whole pages, including the last partial file page.
            self.runtime = (max(FINAL+size,LINUX+len(self.stored))+4095)&~4095
        check(RD % 4096 == 0 and LINUX % 0x200000 == 0 and
              len(self.image) % 64 == 0 and RD - 0x1ff000 >= 0x200000,
              'Unsafe relocation alignment or bounds')
        external_touch = touch and not (linux_r1 or linux_r2 or linux_r3 or linux_r4 or linux_r4_lp)
        self.ramdisk = initramfs(tmp, inputs.get('initramfs.img'), external_touch, userns, busybox)
        check(0x200000+struct.unpack_from('<Q',android,16)[0] <= RD and
              RD+len(self.ramdisk)<=LINUX and self.runtime<=0x6000000,
              'Dual payload does not fit its reserved slots')
        # Only copy /memory/reg from the fixture. Never embed the live
        # Android tree, serial numbers, entropy or Android command line.
        cells = get(tmp/'probe.dtb','/memory','reg','x').split()
        memory = b''.join(struct.pack('>I',int(c,16)) for c in cells)
        check(len(memory)==144 and any(a<=MEM_MIN and a+b>=MEM_END
              for a,b in struct.iter_unpack('>QQ',memory)), 'Unexpected board RAM map')
        dt = tmp/'linux.dtb'
        dt.write_bytes(dtb_bytes)
        check(get(dt,'/aliases','mmc1')=='/soc@0/mmc@8804000' and
              get(dt,'/soc@0/mmc@8804000','status')=='okay','SD controller mismatch')
        put(dt,'/memory@a0000000','reg',*cells,kind='x')
        # Match the complete UH carveout from Samsung's live board DT.
        uh = get(tmp/'probe.dtb','/reserved-memory/uh_guest_region','reg','x')
        check(uh=='0 b1000000 0 3600000','Unknown UH allocation')
        put(dt,'/reserved-memory/uh-guest@b1000000','reg',*uh.split(),kind='x')
        for node in ('ufshc@1d84000','phy@1d80000'):
            path='/soc@0/'+node
            put(dt,path,'status','disabled')
            check(get(dt,path,'status')=='disabled','UFS still enabled')
        if linux_r4_lp:
            for path in ('/soc@0/crypto@1d88000',
                         '/soc@0/crypto@1dfa000',
                         '/soc@0/geniqup@ac0000/serial@a9c000'):
                put(dt,path,'status','disabled')
                check(get(dt,path,'status')=='disabled',f'Unused node still enabled: {path}')
        cmd = inputs['cmdline.txt'].decode().strip()+' gts9_rtc_offset=0'
        if linux_r4_lp:
            drop = {'clk_ignore_unused', 'pd_ignore_unused', 'regulator_ignore_unused'}
            toks = [t for t in cmd.split() if t not in drop]
            toks.extend(['mem_sleep_default=s2idle', 'fw_devlink.sync_state=timeout', 'pcie_aspm.policy=powersave'])
            cmd = ' '.join(toks)
        elif linux_r4:
            cmd += ' mem_sleep_default=s2idle'
        check('gts9_no_internal_writes=1' in cmd.split(),'Internal writes not excluded')
        put(dt,'/chosen','bootargs',cmd)
        self.timing = None
        if timed:
            markers = [0x73590000+i for i in range(22 if icache else 16 if word else 12)]
            put(dt,'/chosen','gts9,boot-timing',*(hex(v) for v in markers),kind='x')
        for name, val in [('start','f00d1234'),('end','f00d5678')]:
            put(dt,'/chosen','linux,initrd-'+name,'0',val,kind='x')
        self.dt = dt.read_bytes()
        check(DT+len(self.dt)<=0x1f0000 and get(dt,'/chosen','bootargs')==cmd,
              'Invalid DTB placement or bootargs')
        def unique(data):
            check(self.dt.count(data)==1,'Ambiguous DTB patch site')
            return self.dt.index(data)
        self.start = unique(bytes.fromhex('00000000f00d1234'))
        self.end = unique(bytes.fromhex('00000000f00d5678'))
        self.mem = unique(memory)
        if timed:
            self.timing = unique(struct.pack('>12I',*markers[:12]))
            check(self.timing%4==0 and self.timing+4*len(markers)<=16384,'Timing offset outside STR range')
        values = dict(DT_OFF=DT,RD_OFF=RD,LINUX_OFF=LINUX,RD_BYTES=len(self.ramdisk),EXTRA_SLIDE=self.extra,
                      LINUX_EXTENT=self.runtime,MIN_BASE=MEM_MIN,MAX_END=MEM_END,
                      DT_START=self.start,DT_END=self.end,DT_MEM=self.mem,REG_LEN=len(memory))
        if compact:
            values.update(PACKED_BYTES=self.packed_bytes,BLOCK_END=BLOCK_END,
                          SAVED_BYTES=self.saved,RAW_BYTES=len(self.image))
        if word:
            self.crc = zlib.crc32(self.stored[4096:BLOCK_END-self.saved])
            values.update(PACKED_CRC=self.crc)
        if timed:
            values.update(DT_TIMING=self.timing)
        if icache:
            values.update(ICACHE_LZ4=1)
        (tmp/'layout.h').write_text(''.join(f'#define {k} {v:#x}ul\n' for k,v in values.items()))

    def payload(self,wrapper):
        check(not any(wrapper[DT:0x1f0000]),'DTB overlaps menu code')
        data=bytearray(wrapper)
        data[DT:DT+len(self.dt)] = self.dt
        data.extend(bytes(RD-len(data)))
        data.extend(self.ramdisk)
        data.extend(bytes(LINUX-len(data)))
        data.extend(self.stored)
        return bytes(data)

    def resolved_dt(self,base):
        data=bytearray(self.dt)
        rd = (base & ~0x1fffff) + RD - self.extra
        struct.pack_into('>Q',data,self.start,rd)
        struct.pack_into('>Q',data,self.end,rd+len(self.ramdisk))
        return bytes(data)
