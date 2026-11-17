import pandas as pd
import pickle
from sklearn.linear_model import LogisticRegression

# Simulated historical eligibility data
data = {
    "age":[18,22,25,30,35,40,19,23,28,32,21,26],
    "income":[200000,250000,300000,400000,500000,600000,180000,220000,350000,450000,240000,280000],
    "student":[1,1,1,0,0,0,1,1,0,0,1,0],
    "category":[1,1,1,0,0,0,1,1,0,0,1,0],  # SC/ST/OBC=1, General=0
    "eligible":[1,1,1,0,0,0,1,1,0,0,1,0]
}

df = pd.DataFrame(data)

X = df[["age","income","student","category"]]
y = df["eligible"]

model = LogisticRegression()
model.fit(X,y)

with open("ml/model_real.pkl","wb") as f:
    pickle.dump(model,f)

print("✅ Real ML model trained and saved as model_real.pkl")
