from flask import Flask, render_template, request
import json
import numpy as np
import pickle

app = Flask(__name__)

# Load schemes
with open("data/all_schemes.json") as f:
    schemes = json.load(f)

# Load ML model
with open("ml/model_real.pkl","rb") as f:
    ml_model = pickle.load(f)

def parse_user_input(text):
    # Very basic NLP, for demo only
    text = text.lower()
    age = income = 0
    student = False
    category = "GENERAL"
    import re
    m_age = re.search(r'(\d+)\s*years', text)
    if m_age: age = int(m_age.group(1))
    m_income = re.search(r'(\d+)\s*(lakh|k)', text)
    if m_income:
        income = int(m_income.group(1))
        if m_income.group(2)=="lakh": income *= 100000
        elif m_income.group(2)=="k": income *= 1000
    if "student" in text: student=True
    for c in ["sc","st","obc"]:
        if c in text: category=c.upper()
    return {"age":age,"income":income,"student":student,"category":category}

def ml_predict(user):
    features = np.array([[user["age"],user["income"],1 if user["student"] else 0,1 if user["category"] in ["SC","ST","OBC"] else 0]])
    return round(ml_model.predict_proba(features)[0][1]*100,2)

@app.route("/", methods=["GET","POST"])
def home():
    eligible=[]
    not_eligible=[]
    if request.method=="POST":
        user=parse_user_input(request.form["details"])
        for s in schemes:
            reasons=[]
            if not(s["min_age"] <= user["age"]): reasons.append("Age not in range")
            if not(user["income"]<=s["max_income"]): reasons.append("Income too high")
            if not(s["student"]==user["student"]): reasons.append("Student status mismatch")
            if not("ALL" in s["category"] or user["category"] in s["category"]): reasons.append("Category mismatch")
            
            score=ml_predict(user)
            
            if len(reasons)==0:
                s_copy = s.copy()
                s_copy["score"]=score
                eligible.append(s_copy)
            else:
                s_copy=s.copy()
                s_copy["reasons"]=reasons
                not_eligible.append(s_copy)
    return render_template("index.html", eligible=eligible, not_eligible=not_eligible)

if __name__=="__main__":
    app.run(debug=True)
