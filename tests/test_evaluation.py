import numpy as np
import pandas as pd
from hydropower_forecasting.evaluation.walk_forward import walk_forward_evaluate

def test_walk_forward_predictions_are_after_train():
    n=40
    frame=pd.DataFrame({"observed_at":pd.date_range("2026-01-01",periods=n,tz="UTC"),"target":np.arange(n,dtype=float),"lag":np.r_[np.nan,np.arange(n-1,dtype=float)]})
    result=walk_forward_evaluate(frame,"target",["lag"],min_train_days=20,model_names=("persistence", "seasonal_naive"))
    assert len(result["predictions"]) == 2 * (n-21)
    assert (result["predictions"]["train_rows"] >= 20).all()
