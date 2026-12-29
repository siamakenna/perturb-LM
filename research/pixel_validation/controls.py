from obtain import Path, block, concurrent, hashlib, pd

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
a["week"] = a.path.str.split("/").str[0]
a = a[(a.rep == 1) & a.dapi.str.contains("_s1_")]
a = a[
    ((a.compound == "DMSO") & (a.concentration == 0) & a.well.isin(["B02", "F11"]))
    | ((a.compound == "taxol") & (a.concentration == 0.3) & a.well.isin(["B11", "F02"]))
]
a = a.sort_values("plate").drop_duplicates(["week", "well"])
print(a.groupby("well").size(), flush=True)
assert len(a) == 40
with concurrent.futures.ThreadPoolExecutor(4) as pool:
    list(pool.map(block, a.groupby("plate")))
for k in ["dapi", "tub"]:
    a[k + "_sha"] = a[k].map(lambda f: hashlib.sha256((Path("tiles") / f).read_bytes()).hexdigest())
a.to_csv("out/controls.csv", index=False)
