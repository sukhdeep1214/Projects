import warnings
import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from sklearn.model_selection import KFold
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.neural_network import MLPRegressor
from sklearn.metrics import r2_score

# 1. Load Data
train = pd.read_csv('train.csv')
test = pd.read_csv('test.csv')

ID_COL = 'Id'
TARGET_COL = 'target'

X = train.drop(columns=[ID_COL, TARGET_COL]).values
y = train[TARGET_COL].values
X_test = test.drop(columns=[ID_COL]).values

# 2. Settings
CLIP_PCT = 3          # first-pass clip of the training targets to the [3rd, 97th] percentile
N_ROUNDS = 2          # rounds of residual-based target clipping
K_SD = 1.0            # clip each target to (model prediction) +/- K_SD * (residual std)
N_DRAWS = 64          # draws used to average predictions over a missing feature value
N_SEEDS_CV = 3        # ensemble size used for cross-validation
N_SEEDS_FINAL = 10    # ensemble size used for the final prediction


def make_model(seed, early_stopping, max_iter):
    return make_pipeline(
        SimpleImputer(strategy='median'),
        StandardScaler(),
        MLPRegressor(hidden_layer_sizes=(128,), alpha=1.0, max_iter=max_iter,
                     early_stopping=early_stopping, n_iter_no_change=30, random_state=seed),
    )


def predict_marginal(model, X_pred, pool, seed):
    # Instead of plugging in the median, average the prediction over values drawn
    # from that feature's training distribution.
    rng = np.random.RandomState(seed)
    out = np.zeros(len(X_pred))
    has_nan = np.isnan(X_pred).any(axis=1)
    if (~has_nan).any():
        out[~has_nan] = model.predict(X_pred[~has_nan])
    if has_nan.any():
        rows = np.repeat(X_pred[has_nan], N_DRAWS, axis=0)
        for j in range(rows.shape[1]):
            miss = np.isnan(rows[:, j])
            if miss.any():
                rows[miss, j] = rng.choice(pool[j], miss.sum())
        out[has_nan] = model.predict(rows).reshape(-1, N_DRAWS).mean(axis=1)
    return out


def fit_chain(X_tr, y_tr, X_pred, seed):
    warnings.filterwarnings('ignore')
    # Pass 0: fit on targets clipped at fixed percentiles of the TRAINING targets only
    lo, hi = np.percentile(y_tr, [CLIP_PCT, 100 - CLIP_PCT])
    y0 = np.clip(y_tr, lo, hi)
    model = make_model(seed, early_stopping=True, max_iter=1500).fit(X_tr, y0)
    # Residual clipping (a robust loss): pull each raw target back to within K_SD residual
    # standard deviations of the current prediction, then refit on the longer schedule.
    for r in range(N_ROUNDS):
        p = model.predict(X_tr)
        sd = np.std(y0 - p)
        y_r = np.clip(y_tr, p - K_SD * sd, p + K_SD * sd)
        model = make_model(seed + 1000 * (r + 1), early_stopping=False, max_iter=1000).fit(X_tr, y_r)
    pool = [X_tr[~np.isnan(X_tr[:, j]), j] for j in range(X_tr.shape[1])]
    return predict_marginal(model, X_pred, pool, seed)


def fit_predict(X_tr, y_tr, X_pred, n_seeds):
    preds = Parallel(n_jobs=-1)(
        delayed(fit_chain)(X_tr, y_tr, X_pred, s) for s in range(n_seeds)
    )
    return np.mean(preds, axis=0)


# 3. Evaluate with 5-Fold Cross-Validation
kf = KFold(n_splits=5, shuffle=True, random_state=42)
cv_scores = []
for tr_idx, va_idx in kf.split(X):
    pred = fit_predict(X[tr_idx], y[tr_idx], X[va_idx], N_SEEDS_CV)
    cv_scores.append(r2_score(y[va_idx], pred))

print(f"5-Fold CV R2 Scores: {np.round(cv_scores, 4)}")
print(f"Mean R2 Score: {np.mean(cv_scores):.4f}")

# 4. Train on Full Data
predictions = fit_predict(X, y, X_test, N_SEEDS_FINAL)

output = pd.DataFrame({
    ID_COL: test[ID_COL],
    TARGET_COL: predictions
})

output.to_csv('Kaur_Sukhdeep_4.csv', index=False)
print("File saved successfully!")

#Output
#5-Fold CV R2 Scores: [0.5204 0.6365 0.6693 0.5162 0.496 ]
#Mean R2 Score: 0.5677
#File saved successfully!
