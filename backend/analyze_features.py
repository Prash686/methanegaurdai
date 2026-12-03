import pandas as pd
import numpy as np


# ==========================================
# LOAD FEATURE DATASET
# ==========================================

INPUT_PATH = "dataset/features/training_features.csv"

df = pd.read_csv(INPUT_PATH)


print()
print("==========================================")
print("       METHANEGUARD AI - FEATURE ANALYSIS")
print("==========================================")
print()


# ==========================================
# BASIC DATASET INFO
# ==========================================

print("===== DATASET INFO =====")
print()

print("Total samples:", len(df))
print("Positive samples:", (df["label"] == 1).sum())
print("Control samples:", (df["label"] == 0).sum())

print()


# ==========================================
# SPLIT POSITIVE / CONTROL
# ==========================================

positive = df[df["label"] == 1]
control = df[df["label"] == 0]


# ==========================================
# FEATURES TO ANALYZE
# ==========================================

feature_columns = [
    "B02_mean",
    "B03_mean",
    "B04_mean",
    "B08_mean",
    "B08_B04_ratio",
    "B08_B03_ratio",
    "B04_B03_ratio",
    "B03_B02_ratio"
]


# ==========================================
# CALCULATE MEANS
# ==========================================

results = []


for feature in feature_columns:

    positive_mean = positive[feature].mean()
    control_mean = control[feature].mean()

    difference = positive_mean - control_mean

    if control_mean != 0:
        difference_percent = (
            difference / control_mean
        ) * 100
    else:
        difference_percent = 0


    results.append({
        "feature": feature,
        "plume_mean": positive_mean,
        "control_mean": control_mean,
        "difference": difference,
        "difference_percent": difference_percent
    })


# ==========================================
# CREATE RESULT TABLE
# ==========================================

results_df = pd.DataFrame(results)


# ==========================================
# SORT BY ABSOLUTE DIFFERENCE
# ==========================================

results_df["abs_difference_percent"] = (
    results_df["difference_percent"].abs()
)

results_df = results_df.sort_values(
    "abs_difference_percent",
    ascending=False
)


# ==========================================
# DISPLAY RESULTS
# ==========================================

print("===== FEATURE COMPARISON =====")
print()

for _, row in results_df.iterrows():

    print(
        f"{row['feature']:20s} | "
        f"Plume: {row['plume_mean']:10.4f} | "
        f"Control: {row['control_mean']:10.4f} | "
        f"Difference: {row['difference_percent']:8.2f}%"
    )


# ==========================================
# SAVE RESULTS
# ==========================================

OUTPUT_PATH = "dataset/features/feature_analysis.csv"

results_df.drop(
    columns=["abs_difference_percent"]
).to_csv(
    OUTPUT_PATH,
    index=False
)


# ==========================================
# SUMMARY
# ==========================================

print()
print("==========================================")
print("              SUMMARY")
print("==========================================")
print()

strongest = results_df.iloc[0]

print(
    "Largest observed feature difference:"
)

print(
    strongest["feature"]
)

print(
    f"Difference: "
    f"{strongest['difference_percent']:.2f}%"
)

print()
print("⚠️ Important:")
print(
    "These differences are exploratory only."
)

print(
    "They do NOT prove methane detection because "
    "Sentinel-2 is not a methane-specific sensor."
)

print()
print("✅ Feature analysis completed.")
print()
print("Saved to:")
print(OUTPUT_PATH)