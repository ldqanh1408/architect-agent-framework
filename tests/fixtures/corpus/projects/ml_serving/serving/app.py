"""Model server: loads the registered model and answers prediction requests."""

import mlflow
from fastapi import FastAPI

app = FastAPI()
model = mlflow.pyfunc.load_model("models:/churn/Production")


@app.post("/predict")
def predict(features: dict):
    return {"churn_probability": float(model.predict([features])[0])}
