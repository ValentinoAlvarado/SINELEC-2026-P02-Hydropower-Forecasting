from __future__ import annotations
import pandas as pd
import pytest
from hydropower_forecasting.models.timeseries_trainer import TimeSeriesExperimentError, validate_experiment_frame

def config():
    return {"project":{"target_frequency":"15min"},"model":{"prediction_length_steps":4},"scientific_gates":{"target_unit_confirmed":True,"point_crosswalk_approved":True,"source_availability_audited":True,"training_authorized":True}}

def frame():
    return pd.DataFrame({"entity_id":["A"]*12,"interval_end":pd.date_range("2025-01-01 00:15",periods=12,freq="15min"),"active_power_mw_15min":range(12),"streamflow_m3_s":[2.0]*12})

def test_accepts_regular_multivariate_panel():
    result, features = validate_experiment_frame(frame(), config())
    assert len(result)==12 and features==["streamflow_m3_s"]

def test_blocks_unapproved_gates():
    cfg=config(); cfg["scientific_gates"]["point_crosswalk_approved"]=False
    with pytest.raises(TimeSeriesExperimentError,match="Scientific authorization"):
        validate_experiment_frame(frame(),cfg)

def test_blocks_no_covariates():
    with pytest.raises(TimeSeriesExperimentError,match="No multivariate"):
        validate_experiment_frame(frame().drop(columns="streamflow_m3_s"),config())

def test_blocks_irregular_series():
    data=frame(); data.loc[5:,"interval_end"] += pd.Timedelta(minutes=15)
    with pytest.raises(TimeSeriesExperimentError,match="regular 15-minute"):
        validate_experiment_frame(data,config())

def test_blocks_short_series():
    with pytest.raises(TimeSeriesExperimentError,match="at least 12"):
        validate_experiment_frame(frame().iloc[:8],config())
