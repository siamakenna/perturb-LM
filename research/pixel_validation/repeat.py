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
a = a[(a.rep == 2) & a.dapi.str.contains("_s1_")]
d = pd.read_csv("out/selection.csv")
d = d[~d.compound.isin(["taxol", "DMSO"])]
keys = ["week", "compound", "concentration", "well"]
a = d[keys + ["moa"]].merge(a, on=keys, validate="one_to_many")
assert len(a) == 32 and a.compound.is_unique and set(a.plate).isdisjoint(d.plate)
with concurrent.futures.ThreadPoolExecutor(5) as pool:
    jobs = [pool.submit(block, item) for item in a.groupby("plate")]
    for job in jobs:
        try:
            job.result()
        except Exception as e:
            print("FAIL", str(e)[:150], flush=True)
            raise
for k in ["dapi", "tub"]:
    a[k + "_sha"] = a[k].map(lambda f: hashlib.sha256((Path("tiles") / f).read_bytes()).hexdigest())
a.to_csv("out/repeat.csv", index=False)
