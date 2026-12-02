"""Build and verify the MZ-700/1500 LSX-Dodgers FAT12 D88 image."""

from __future__ import annotations

import argparse
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import M2KD88


ROOT = Path(__file__).resolve().parent
DISK_DIR = ROOT / "disk"
DRIVER_SOURCE = ROOT.parent / "LD-hdd" / "hddm7.asm"
TRACKS = 40
HEADS = 2
SECTORS_PER_TRACK = 9
TOTAL_SECTORS = TRACKS * HEADS * SECTORS_PER_TRACK
D88_HEADER_SIZE = 0x2B0
SECTOR_SIZE = 512
SPECIAL_LBA = 9
MZT_LBA = 10
RESERVED = 1
FAT_COUNT = 2
FAT_SECTORS = 2
ROOT_ENTRIES = 64
ROOT_SECTORS = ROOT_ENTRIES * 32 // SECTOR_SIZE
DATA_LBA = RESERVED + FAT_COUNT * FAT_SECTORS + ROOT_SECTORS
MEDIA = 0xF0
INVERT = bytes(value ^ 0xFF for value in range(256))
COMMAND_NAMES = M2KD88.COMMANDS


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def fat_get(fat: bytearray, cluster: int) -> int:
    offset = cluster * 3 // 2
    value = fat[offset] | (fat[offset + 1] << 8)
    return (value >> 4) & 0xFFF if cluster & 1 else value & 0xFFF


def fat_set(fat: bytearray, cluster: int, value: int) -> None:
    offset = cluster * 3 // 2
    old = fat[offset] | (fat[offset + 1] << 8)
    new = ((old & 0x000F) | ((value & 0xFFF) << 4)
           if cluster & 1 else (old & 0xF000) | (value & 0xFFF))
    fat[offset:offset + 2] = struct.pack("<H", new)


def sector_count(data: bytes) -> int:
    return (len(data) + SECTOR_SIZE - 1) // SECTOR_SIZE


def assemble(assembler: str, source: str, output: Path) -> bytes:
    subprocess.run(
        [assembler, "-f", "-gap", "0", "-lst", "-sym", "-bin",
         str(output), "-i", source],
        cwd=ROOT,
        check=True,
    )
    return output.read_bytes()


def load_driver(assembler: str, path: Path | None, mzt: bytes) -> bytes:
    symbols = M2KD88.read_symbols(ROOT / "M7.SYM")
    require(symbols["VER"] == 0x164 and symbols["MAC"] == 1,
            "HDDM7 requires LSX-Dodgers 1.64 for MZ-700/1500")
    if path is None:
        require(DRIVER_SOURCE.is_file(),
                f"Missing {DRIVER_SOURCE}; place LD-hdd beside LSX-Dodgers or use --driver")
        with TemporaryDirectory() as temp:
            output = Path(temp) / "hddm7.com"
            subprocess.run([
                assembler, "-f", "-bin", str(output), "-i", DRIVER_SOURCE.name,
                "-dl", f"M7_BPB2DPB_IMPL=${symbols['BPB2DPB']:04X}",
            ], cwd=DRIVER_SOURCE.parent, check=True)
            driver = output.read_bytes()
    else:
        driver = path.read_bytes()

    # AILZ80ASM stores the relocated DOS immediately after the bootstrap.
    base = symbols["INITE"] - symbols["OFFSET"] - symbols["BDOS"]
    expected = b"".join(mzt[base + address:base + address + size]
                        for address, size in ((symbols["BDOS"], 3), (symbols["IO_BDOS"], 5),
                                              (symbols["CPM_WBOOT"], 3), (0xD006, 6),
                                              (symbols["_BPB2DPB"], 3)))
    require(len(expected) == 20 and expected in driver,
            "HDDM7 does not match this MZ-700 DOS build; rebuild it or omit --driver")
    return driver


def boot_sector() -> bytes:
    sector = bytearray(SECTOR_SIZE)
    sector[:11] = b"\xeb\x3c\x90M7FAT12 "
    struct.pack_into(
        "<HBHBHHBHHHII", sector, 11, SECTOR_SIZE, 1, RESERVED,
        FAT_COUNT, ROOT_ENTRIES, TOTAL_SECTORS, MEDIA, FAT_SECTORS,
        SECTORS_PER_TRACK, HEADS, 0, 0,
    )
    sector[38] = 0x29
    sector[43:54] = b"LSX MZ700  "
    sector[54:62] = b"FAT12   "
    sector[-2:] = b"\x55\xaa"
    return bytes(sector)


def fat_name(name: str) -> bytes:
    stem, dot, extension = name.upper().partition(".")
    require(1 <= len(stem) <= 8 and len(extension) <= 3,
            f"invalid 8.3 name: {name}")
    return f"{stem:<8}{extension:<3}".encode("ascii")


def build_image(ipl: bytes, mzt: bytes, driver: bytes,
                commands: list[tuple[bytes, bytes, int]]) -> bytearray:
    require(len(ipl) == 256, "MZ-700 IPL must be exactly 256 bytes")
    require(ipl[:7] == b"\x03IPLPRO", "invalid MZ-700 IPL signature")
    require(DATA_LBA == 9 and MZT_LBA == 10, "unexpected FAT layout")
    sectors = [bytearray(SECTOR_SIZE) for _ in range(TOTAL_SECTORS)]
    sectors[SPECIAL_LBA] = bytearray(256)
    sectors[0][:] = boot_sector()
    fat = bytearray(FAT_SECTORS * SECTOR_SIZE)
    fat[:3] = bytes((MEDIA, 0xFF, 0xFF))
    fat_set(fat, 2, 0xFF7)       # reserve the IPL cluster

    files = [(b"LD      MZT", mzt, 0x07),
             (b"HDDM7   COM", driver, 0x20), *commands]
    root = bytearray(ROOT_SECTORS * SECTOR_SIZE)
    lba = MZT_LBA
    for index, (name, data, attributes) in enumerate(files):
        count = sector_count(data)
        require(index < ROOT_ENTRIES and count and lba + count <= TOTAL_SECTORS,
                f"file does not fit: {name!r}")
        start_cluster = lba - DATA_LBA + 2
        root[index * 32:index * 32 + 11] = name
        root[index * 32 + 11] = attributes
        struct.pack_into("<HI", root, index * 32 + 26, start_cluster, len(data))
        for offset in range(count):
            cluster = start_cluster + offset
            fat_set(fat, cluster, 0xFFF if offset == count - 1 else cluster + 1)
            chunk = data[offset * SECTOR_SIZE:(offset + 1) * SECTOR_SIZE]
            sectors[lba + offset][:] = chunk.ljust(SECTOR_SIZE, b"\0")
        lba += count

    sectors[SPECIAL_LBA][:] = bytes(value ^ 0xFF for value in ipl)
    for copy in range(FAT_COUNT):
        start = RESERVED + copy * FAT_SECTORS
        for offset in range(FAT_SECTORS):
            sectors[start + offset][:] = fat[offset * SECTOR_SIZE:(offset + 1) * SECTOR_SIZE]
    for offset in range(ROOT_SECTORS):
        sectors[DATA_LBA - ROOT_SECTORS + offset][:] = root[offset * SECTOR_SIZE:(offset + 1) * SECTOR_SIZE]

    image = bytearray(D88_HEADER_SIZE)
    image[:11] = b"LSX MZ-700 "
    for track in range(TRACKS * HEADS):
        struct.pack_into("<I", image, 0x20 + track * 4, len(image))
        cylinder, head = divmod(track, HEADS)
        for record in range(1, SECTORS_PER_TRACK + 1):
            lba = track * SECTORS_PER_TRACK + record - 1
            data = sectors[lba]
            image.extend(struct.pack(
                "<BBBBH8xH", cylinder, head, record,
                1 if lba == SPECIAL_LBA else 2,
                SECTORS_PER_TRACK, len(data),
            ))
            image.extend(data)
    struct.pack_into("<I", image, 0x1C, len(image))
    return image


def unpack(image: bytes) -> list[bytes]:
    sectors = []
    offset = D88_HEADER_SIZE
    for track in range(TRACKS * HEADS):
        require(struct.unpack_from("<I", image, 0x20 + track * 4)[0] == offset,
                f"track offset {track}")
        for record in range(1, SECTORS_PER_TRACK + 1):
            header = struct.unpack_from("<BBBBH8xH", image, offset)
            lba = len(sectors)
            size = 256 if lba == SPECIAL_LBA else SECTOR_SIZE
            require(header == (track // HEADS, track % HEADS, record,
                               1 if size == 256 else 2,
                               SECTORS_PER_TRACK, size), f"D88 sector {lba}")
            offset += 16
            sectors.append(image[offset:offset + size])
            offset += size
    require(offset == len(image), "D88 trailing data")
    return sectors


def verify(image: bytes, ipl: bytes, mzt: bytes, driver: bytes,
           commands: list[tuple[bytes, bytes, int]]) -> None:
    require(struct.unpack_from("<I", image, 0x1C)[0] == len(image), "D88 size")
    sectors = unpack(image)
    require(sectors[SPECIAL_LBA] == bytes(value ^ 0xFF for value in ipl), "IPL data")
    bpb = sectors[0]
    require(struct.unpack_from("<HBHBHHBHHH", bpb, 11) ==
            (SECTOR_SIZE, 1, RESERVED, FAT_COUNT, ROOT_ENTRIES,
             TOTAL_SECTORS, MEDIA, FAT_SECTORS, SECTORS_PER_TRACK, HEADS),
            "FAT12 BPB")
    fat = b"".join(sectors[RESERVED:RESERVED + FAT_SECTORS])
    fat2 = b"".join(sectors[RESERVED + FAT_SECTORS:DATA_LBA - ROOT_SECTORS])
    require(fat == fat2 and fat_get(bytearray(fat), 2) == 0xFF7, "FAT copies/IPL")
    root_start = DATA_LBA - ROOT_SECTORS
    root = b"".join(sectors[root_start:DATA_LBA])
    files = [(b"LD      MZT", mzt), (b"HDDM7   COM", driver)] + [
        (name, data) for name, data, _ in commands]
    for index, (name, data) in enumerate(files):
        entry = root[index * 32:index * 32 + 32]
        start, length = struct.unpack_from("<HI", entry, 26)
        require(entry[:11] == name and length == len(data), f"root entry {name!r}")
        count = sector_count(data)
        for offset in range(count):
            cluster = start + offset
            require(fat_get(fat, cluster) == (0xFFF if offset == count - 1 else cluster + 1),
                    f"FAT chain {name!r}")
        first_lba = DATA_LBA + (start - 2)
        actual = b"".join(sectors[first_lba:first_lba + count])[:length]
        require(actual == data, f"file data {name!r}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assembler", default=None)
    parser.add_argument("-o", "--output", type=Path,
                        default=DISK_DIR / "ldmz700hdd.d88")
    parser.add_argument("--driver", type=Path, help="use a matching prebuilt HDDM7.COM")
    args = parser.parse_args()
    assembler = args.assembler or "AILZ80ASM.exe"
    mzt = assemble(assembler, "M7.ASM", ROOT / "LD.MZT")
    require(sector_count(mzt) <= 20, "LD.MZT exceeds the MZ-700 IPL load size")
    driver = load_driver(assembler, args.driver, mzt)
    ipl = assemble(assembler, "M7IPL.ASM", ROOT / "M7IPL.BIN")
    # AILZ80ASM's -gap 0 suppresses trailing DS bytes.  The IPL format is
    # nevertheless one physical 256-byte record, so materialize that padding
    # in the generated binary before placing it in the D88 image.
    require(len(ipl) <= 256, f"MZ-700 IPL is too large: {len(ipl)} bytes")
    ipl = ipl.ljust(256, b"\0")
    (ROOT / "M7IPL.BIN").write_bytes(ipl)
    commands = M2KD88.assemble_commands(assembler)
    image = build_image(ipl, mzt, driver, commands)
    verify(image, ipl, mzt, driver, commands)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(image)
    print(f"Wrote {args.output} ({len(image)} bytes)")
    print(f"MZT {len(mzt)} bytes, IPL {len(ipl)} bytes, HDDM7 {len(driver)} bytes")
    print("Bundled COM commands: " + ", ".join(COMMAND_NAMES))
    print("Verified MZ-700 IPL inversion, FAT12, file chains and D88 geometry")


if __name__ == "__main__":
    main()
