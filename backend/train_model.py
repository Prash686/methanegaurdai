import os
import joblib
import pandas as pd

from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupShuffleSplit
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix,
    classification_report
)

# ============================================================
# METHANEGUARD AI
# TRAIN + TEST MODULE
# ============================================================

INPUT_CSV = "dataset/features_500_multiband.csv"
MODEL_PATH = "dataset/methaneguard_random_forest.pkl"

print("=" * 70)
print("METHANEGUARD AI")
print("RANDOM FOREST TRAIN + TEST")
print("=" * 70)

# ------------------------------------------------------------
# 1. Load dataset
# ------------------------------------------------------------
df = pd.read_csv(INPUT_CSV)

print(f"\nDataset rows : {len(df)}")
print(f"Columns      : {len(df.columns)}")

# ------------------------------------------------------------
# 2. Target + groups
# ------------------------------------------------------------
TARGET = "label"
GROUP = "sample_id"

# Columns that should NOT be used as ML features
DROP_COLUMNS = [
    "patch_file",
    "sample_id",
    "label",
    "class",
    "patch_no"
]

X = df.drop(columns=DROP_COLUMNS, errors="ignore")
y = df[TARGET]
groups = df[GROUP]

# Keep only numeric columns
X = X.select_dtypes(include=["number"])

# Replace invalid values
X = X.replace([float("inf"), float("-inf")], pd.NA)
X = X.fillna(X.median())

print(f"\nFeatures used : {X.shape[1]}")
print(f"Positive      : {(y == 1).sum()}")
print(f"Control       : {(y == 0).sum()}")

print("\nFeature columns:")
for col in X.columns:
    print(f"  - {col}")

# ------------------------------------------------------------
# 3. Group-based Train/Test split
# ------------------------------------------------------------
# All patches from the same MARS observation stay
# in either train OR test. This prevents leakage.

splitter = GroupShuffleSplit(
    n_splits=1,
    test_size=0.20,
    random_state=42
)

train_idx, test_idx = next(
    splitter.split(X, y, groups=groups)
)

X_train = X.iloc[train_idx]
X_test = X.iloc[test_idx]

y_train = y.iloc[train_idx]
y_test = y.iloc[test_idx]

print("\n" + "=" * 70)
print("TRAIN / TEST SPLIT")
print("=" * 70)

print(f"Training samples : {len(X_train)}")
print(f"Testing samples  : {len(X_test)}")

print(f"Training groups  : {groups.iloc[train_idx].nunique()}")
print(f"Testing groups   : {groups.iloc[test_idx].nunique()}")

print(f"\nTrain positive : {(y_train == 1).sum()}")
print(f"Train control  : {(y_train == 0).sum()}")

print(f"Test positive  : {(y_test == 1).sum()}")
print(f"Test control   : {(y_test == 0).sum()}")

# ------------------------------------------------------------
# 4. Train Random Forest
# ------------------------------------------------------------
print("\n" + "=" * 70)
print("TRAINING RANDOM FOREST")
print("=" * 70)

model = RandomForestClassifier(
    n_estimators=300,
    max_depth=None,
    min_samples_split=2,
    min_samples_leaf=1,
    class_weight="balanced",
    random_state=42,
    n_jobs=-1
)

model.fit(X_train, y_train)

print("✅ Model training complete")

# ------------------------------------------------------------
# 5. Test model
# ------------------------------------------------------------
y_pred = model.predict(X_test)

accuracy = accuracy_score(y_test, y_pred)
precision = precision_score(
    y_test,
    y_pred,
    zero_division=0
)
recall = recall_score(
    y_test,
    y_pred,
    zero_division=0
)
f1 = f1_score(
    y_test,
    y_pred,
    zero_division=0
)

cm = confusion_matrix(y_test, y_pred)

print("\n" + "=" * 70)
print("TEST RESULTS")
print("=" * 70)

print(f"\nAccuracy  : {accuracy:.4f}")
print(f"Precision : {precision:.4f}")
print(f"Recall    : {recall:.4f}")
print(f"F1 Score  : {f1:.4f}")

print("\nConfusion Matrix:")
print(cm)

print("\nClassification Report:")
print(
    classification_report(
        y_test,
        y_pred,
        target_names=["Control", "Positive"],
        zero_division=0
    )
)

# ------------------------------------------------------------
# 6. Feature importance
# ------------------------------------------------------------
importance = pd.DataFrame({
    "feature": X.columns,
    "importance": model.feature_importances_
})

importance = importance.sort_values(
    "importance",
    ascending=False
)

print("\n" + "=" * 70)
print("TOP FEATURE IMPORTANCE")
print("=" * 70)

print(
    importance.head(10).to_string(index=False)
)

# ------------------------------------------------------------
# 7. Save model
# ------------------------------------------------------------
os.makedirs(
    os.path.dirname(MODEL_PATH),
    exist_ok=True
)

joblib.dump(
    {
        "model": model,
        "features": list(X.columns)
    },
    MODEL_PATH
)

print("\n" + "=" * 70)
print("MODEL SAVED")
print("=" * 70)

print(f"Model : {MODEL_PATH}")

print("\n✅ TRAIN + TEST MODULE COMPLETE")