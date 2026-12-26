#!/usr/bin/env python3
"""Rebuild hook_judge.json, and print the numbers in patterns.json, from the open data they came from. You only need this to check the work.

    pip install pandas pyarrow scikit-learn
    git clone https://github.com/ains-arch/upworthy-hierarchy    then unzip the .csv files of the Upworthy Research Archive inside it
    git clone https://github.com/yoloytang/Ads-1k
    git clone https://github.com/sahanbull/VLE-Dataset
    python experience/build_from_data.py --upworthy FOLDER --ads FOLDER --lectures FOLDER [--write]

The judge learns from the confirmatory part of the archive and is tested on the exploratory and holdout parts, which it never sees.
Tests from 25 June 2013 to 10 January 2014 are left out, because the archive's authors found that visitors weren't always split at random then.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from experience.hook_judge import signs, terms  # noqa: E402


def one(folder: Path, pattern: str) -> Path:
    found = sorted(folder.rglob(pattern))
    if not found:
        sys.exit(f"There is no {pattern} in {folder}.")
    return found[0]


def headline_tests(folder: Path, part: str):
    import pandas as pd
    d = pd.read_csv(one(folder, f"*{part}*.csv"), low_memory=False)
    when = pd.to_datetime(d.created_at, format="mixed")
    d = d[~((when >= "2013-06-25") & (when <= "2014-01-10")) & (d.impressions >= 500) & d.headline.notna()].copy()
    d["group"] = d.clickability_test_id.astype(str) + "|" + d.eyecatcher_id.astype(str)  # the same test and the same picture, so only the words differ
    d = d.groupby(["group", "clickability_test_id", "headline"], as_index=False)[["impressions", "clicks"]].sum()
    d = d[(d.groupby("group").headline.transform("nunique") > 1) & (d.groupby("group").clicks.transform("sum") > 0)]
    return d.reset_index(drop=True)


def pairs(d, least_z: float, cap: int):
    import numpy as np
    random, first, second, strength = np.random.default_rng(0), [], [], []
    shown, clicks = d.impressions.values, d.clicks.values
    for members in d.groupby("group").indices.values():
        both = [(i, j) for k, i in enumerate(members) for j in members[k + 1:]]
        random.shuffle(both)
        taken = 0
        for i, j in both:
            p = (clicks[i] + clicks[j]) / (shown[i] + shown[j])
            spread = (p * (1 - p) * (1 / shown[i] + 1 / shown[j])) ** 0.5
            if spread and abs(z := (clicks[i] / shown[i] - clicks[j] / shown[j]) / spread) >= least_z:
                first.append(i), second.append(j), strength.append(z)
                taken += 1
            if taken >= cap:
                break
    return np.array(first), np.array(second), np.array(strength)


def judge(folder: Path) -> dict:
    import numpy as np
    import pandas as pd
    import scipy.sparse as sparse
    from sklearn.feature_extraction.text import CountVectorizer
    from sklearn.linear_model import LogisticRegression

    learn, check = headline_tests(folder, "confirmatory"), pd.concat([headline_tests(folder, "exploratory"), headline_tests(folder, "holdout")], ignore_index=True)
    table = lambda d: pd.DataFrame([signs(h) for h in d.headline])  # noqa: E731

    def fit(d, a, b, z, softness):
        words = CountVectorizer(analyzer=lambda h: sorted(terms(h)), min_df=25, max_features=4000, binary=True)
        counted, found = words.fit_transform(d.headline), table(d)
        mean, spread = found.mean(), found.std()
        all_of_it = sparse.hstack([counted, sparse.csr_matrix(((found - mean) / spread).values)]).tocsr()
        difference, won = all_of_it[a] - all_of_it[b], (z > 0).astype(int)
        model = LogisticRegression(C=softness, fit_intercept=False, max_iter=3000)
        model.fit(sparse.vstack([difference, -difference]), np.r_[won, 1 - won], np.r_[abs(z), abs(z)])
        return words, mean, spread, model.coef_[0]

    def marks(model, d):
        words, mean, spread, weights = model
        return np.asarray(sparse.hstack([words.transform(d.headline), sparse.csr_matrix(((table(d) - mean) / spread).values)]).tocsr() @ weights).ravel()

    a, b, z = pairs(learn, 1.0, 6)
    inside = (pd.factorize(learn.clickability_test_id)[0] % 5 != 0)[a]
    best = (0.0, 0.0)
    for softness in (0.003, 0.01, 0.03):  # chosen inside the learning part, never on the test part
        s = marks(fit(learn, a[inside], b[inside], z[inside], softness), learn)
        clear = ~inside & (abs(z) >= 1.96)
        best = max(best, (float(np.mean((s[a[clear]] > s[b[clear]]) == (z[clear] > 0))), softness))
    model = fit(learn, a, b, z, best[1])
    words, mean, spread, weights = model
    names = words.get_feature_names_out()
    out = {"signs": {k: [round(float(w), 4), round(float(mean[k]), 4), round(float(spread[k]), 4)] for k, w in zip(mean.index, weights[len(names):])},
           "words": {n: round(float(w), 3) for n, w in zip(names, weights) if abs(w) > 0.03}}
    s = marks(model, check)
    a, b, z = pairs(check, 1.96, 99)
    out["steepness"] = round(float(LogisticRegression(fit_intercept=False, C=1e6).fit(np.r_[s[a] - s[b], s[b] - s[a]][:, None], np.r_[z > 0, z <= 0]).coef_[0][0]), 3)
    out.update(trained_on_tests=int(learn.clickability_test_id.nunique()), tested_on_tests=int(check.clickability_test_id.nunique()), tested_on_pairs=len(a), accuracy_pct=round(100 * float(np.mean((s[a] > s[b]) == (z > 0))), 1))
    return out


def sign_effects(d, rounds: int = 200) -> dict:
    """How much each sign changes the clicks inside one test, in percent, with the others held equal. The range comes from redrawing whole tests."""
    import numpy as np
    import pandas as pd
    weight, group, test = d.impressions.values.astype(float), pd.factorize(d.group)[0], pd.factorize(d.clickability_test_id)[0]
    total = np.bincount(group, weight)
    inside = lambda v: v - (np.bincount(group, v * weight) / total)[group]  # noqa: E731
    clicks = np.bincount(group, d.clicks.values.astype(float))
    result = inside(d.clicks.values / weight / (clicks / total)[group])
    found = pd.DataFrame([signs(h) for h in d.headline]).drop(columns=["very_short", "very_long"])
    x = np.column_stack([inside(found[c].values.astype(float)) for c in found])
    count = test.max() + 1
    left, right = np.zeros((count, x.shape[1], x.shape[1])), np.zeros((count, x.shape[1]))
    np.add.at(left, test, x[:, :, None] * x[:, None, :] * weight[:, None, None])
    np.add.at(right, test, x * (result * weight)[:, None])
    random, drawn = np.random.default_rng(1), []
    for _ in range(rounds):
        times = np.bincount(random.integers(0, count, count), minlength=count)
        drawn.append(np.linalg.solve(np.tensordot(times, left, 1), times @ right))
    low, high = np.percentile(drawn, [2.5, 97.5], axis=0) * 100
    middle = np.linalg.solve(left.sum(0), right.sum(0)) * 100
    return {name: [round(float(v), 1) for v in values] for name, *values in zip(found.columns, middle, low, high)}


def ads(folder: Path) -> dict:
    data = json.loads(one(folder, "data_info.json").read_text(encoding="utf-8"))
    brand = {"品牌名称强化", "logo强化", "slogan强化"}
    known = {f"{t}s": round(100 * sum(any(p["segment"][0] <= t and brand & set(p["labels"]) for p in ad) for ad in data.values()) / len(data)) for t in (3, 5, 10, 15, 20, 30)}
    return {"ads": len(data), "pieces": sum(map(len, data.values())), "brand_made_clear_by_pct": known, "most_used_labels": Counter(x for ad in data.values() for p in ad for x in p["labels"]).most_common(10)}


def lectures(folder: Path) -> dict:
    import pandas as pd
    d = pd.read_csv(one(folder, "VLE_12k_dataset_v1.csv"))
    d = d[d.categories.notna() & (d.word_count > 200) & (d.duration > 60) & (d.num_learners >= 5)]
    minutes = d.duration / 60
    bands = pd.cut(minutes, [0, 3, 6, 10, 20, 40, 60, 400])
    return {"lectures": len(d), "words": int(d.word_count.sum()), "viewers": int(d.num_learners.sum()), "typical_minutes_watched": {str(k): round(float(v), 1) for k, v in (d.med_engagement * minutes).groupby(bands, observed=True).median().items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    for name in ("upworthy", "ads", "lectures"):
        parser.add_argument(f"--{name}", type=Path)
    parser.add_argument("--write", action="store_true", help="replace hook_judge.json with the new one")
    given = parser.parse_args()
    if given.ads:
        print(json.dumps(ads(given.ads), indent=1, ensure_ascii=False))
    if given.lectures:
        print(json.dumps(lectures(given.lectures), indent=1))
    if given.upworthy:
        print(json.dumps({"change in clicks, low, high": sign_effects(headline_tests(given.upworthy, "confirmatory"))}, indent=1))
        new = judge(given.upworthy)
        print(json.dumps({k: v for k, v in new.items() if k not in {"words", "signs"}}, indent=1))
        if given.write:
            file = HERE / "hook_judge.json"
            file.write_text(json.dumps({**json.loads(file.read_text(encoding="utf-8")), **new}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            print(f"Wrote {file}")
