import concurrent.futures
import hashlib
import io
import re
import struct
import subprocess
import zipfile
import zlib
from pathlib import Path

import pandas as pd


def part(plate, r):
    url = "https://data.broadinstitute.org/bbbc/BBBC021/BBBC021_v1_images_" + plate + ".zip"
    res = subprocess.check_output(
        [
            "curl",
            "-q",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--retry",
            "2",
            "--max-time",
            "55",
            "-fsSL",
            "-D",
            "-",
            "--max-filesize",
            "4000000",
            "-r",
            r,
            url,
        ]
    )
    m = re.search(rb"content-range: bytes (\d+)-(\d+)/(\d+)", res, re.I)
    if not m:
        raise ValueError("No Content-Range")
    a, b, size = map(int, m.groups())
    if not r.startswith("-") and a != int(r.split("-")[0]):
        raise ValueError("offset")
    return res[-(b - a + 1) :], a


def block(item):
    plate, df = item
    data, base = part(plate, "-330000")
    files = zipfile.ZipFile(io.BytesIO(data))
    for row in df.itertuples():
        for key in [row.dapi, row.tub]:
            path = Path("tiles") / key
            entry = next(e for e in files.infolist() if e.filename.endswith("/" + key))
            if not path.exists():
                start = entry.header_offset + base
                raw, _ = part(plate, f"{start}-{start + entry.compress_size + 500}")
                if raw[:4] != b"PK\x03\x04":
                    raise ValueError("location")
                i = 30 + sum(struct.unpack_from("<HH", raw, 26))
                buf = raw[i : i + entry.compress_size]
                pixels = zlib.decompress(buf, -15) if entry.compress_type == 8 else buf
                if len(pixels) != entry.file_size or zlib.crc32(pixels) != entry.CRC:
                    raise ValueError("CRC")
                path.write_bytes(pixels)
            if zlib.crc32(path.read_bytes()) != entry.CRC:
                raise ValueError(key)
    print(plate, len(df), flush=True)


if __name__ == "__main__":
    a = pd.read_csv("image.csv")
    a.columns = [
        "table",
        "n",
        "dapi",
        "path",
        "tub",
        "tp",
        "actin",
        "ap",
        "plate",
        "well",
        "rep",
        "compound",
        "concentration",
    ]
    a = a.merge(pd.read_csv("moa.csv"))
    a["week"] = a.path.str.split("/").str[0]
    a = a[(a.rep == 1) & a.dapi.str.contains("_s1_")]
    a = a.sort_values(
        ["compound", "concentration", "plate", "well"], ascending=[True, False, True, True]
    )
    ctrl = a.compound.isin(["taxol", "DMSO"])
    d = pd.concat(
        [a[~ctrl].drop_duplicates("compound"), a[ctrl].drop_duplicates(["week", "compound"])],
        ignore_index=True,
    )
    d.to_csv("selection.csv", index=False)
    print(len(d), d.compound.nunique(), d.week.nunique(), flush=True)
    with concurrent.futures.ThreadPoolExecutor(7) as pool:
        jobs = [pool.submit(block, item) for item in d.groupby("plate")]
        for job in jobs:
            try:
                job.result()
            except Exception as e:
                print("FAIL", str(e)[:160], flush=True)
                raise
    for key in ["dapi", "tub"]:
        d[key + "_sha"] = d[key].map(
            lambda k: hashlib.sha256((Path("tiles") / k).read_bytes()).hexdigest()
        )
    d.to_csv("out/selection.csv", index=False)
