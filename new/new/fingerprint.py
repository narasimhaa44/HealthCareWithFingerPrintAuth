import torch
from PIL import Image
import numpy as np
import pandas as pd
import hnswlib
from torchvision import transforms
from sklearn.metrics.pairwise import cosine_similarity
from pymongo import MongoClient

# ------------------------
# 1. Load CNN Model
# ------------------------
import torch.nn as nn
import torch.nn.functional as F
from cryptography.fernet import Fernet

# Load the encryption key
with open("secret.key", "rb") as key_file:
    key = key_file.read()
cipher = Fernet(key)


class FingerprintCNN(nn.Module):
    def __init__(self, embedding_dim=128):
        super(FingerprintCNN, self).__init__()
        self.conv = nn.Sequential(
            nn.Conv2d(1, 32, kernel_size=3, stride=1, padding=1),
            nn.ReLU(),
            nn.MaxPool2d(2),
            
            nn.Conv2d(32, 64, kernel_size=3, stride=1, padding=1),
            nn.ReLU(),
            nn.MaxPool2d(2),
            
            nn.Conv2d(64, 128, kernel_size=3, stride=1, padding=1),
            nn.ReLU(),
            nn.AdaptiveAvgPool2d((1, 1))
        )
        self.fc = nn.Linear(128, embedding_dim)

    def forward(self, x):
        x = self.conv(x)
        x = x.view(x.size(0), -1)
        x = F.normalize(self.fc(x))
        return x

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
model = FingerprintCNN().to(device)
model.load_state_dict(torch.load("fingerprint_cnn_10k.pth", map_location=device))
model.eval()

# ------------------------
# 2. Load embeddings & ANN index
# ------------------------
with open("embeddings_10k.enc", "rb") as f:
    enc_data = f.read()
dec_data = cipher.decrypt(enc_data)
embeddings = np.frombuffer(dec_data, dtype=np.float32).reshape(-1, 128)

image_ids = pd.read_csv("image_ids_10k.csv")["image_path"].tolist()

ann_index = hnswlib.Index(space='cosine', dim=embeddings.shape[1])
ann_index.load_index("fingerprint_ann_10k.bin")
ann_index.set_ef(50)

# ------------------------
# 3. Image preprocessing
# ------------------------
transform = transforms.Compose([
    transforms.Resize((128, 128)),
    transforms.ToTensor(),
    transforms.Normalize([0.5], [0.5])
])

def get_embedding(img_path):
    img = Image.open(img_path).convert("L")
    img_tensor = transform(img).unsqueeze(0).to(device)
    with torch.no_grad():
        emb = model(img_tensor).cpu().numpy()
    return emb

# ------------------------
# 4. MongoDB Setup
# ------------------------
client = MongoClient("mongodb://localhost:27017/")  # update URI if using Atlas
db = client["fingerprintDB"]
db1=client["patientDashboard"]
collection = db["fingerprints"]
collection1=db1["patients"]

# ------------------------
# 5. Find best match & user info
# ------------------------
def find_best_match(img_path, top_k=5):
    emb = get_embedding(img_path)
    labels, _ = ann_index.knn_query(emb, k=top_k)
    top_indices = labels[0]
    top_embeddings = embeddings[top_indices]
    sims = cosine_similarity(emb, top_embeddings)[0]
    best_idx_in_top = sims.argmax()
    best_match_index = top_indices[best_idx_in_top]
    match_path = image_ids[best_match_index]
    similarity = sims[best_idx_in_top]

    # Extract unique_id from image path
    unique_id = match_path.split("/")[-1]  # keeps the .BMP
    user_data = collection1.find_one({"PatientID": unique_id}, {"_id": 0})
    if similarity == 1.0:
        user_data = collection1.find_one({"PatientID": unique_id}, {"_id": 0})
    else:
        user_data = None
    return unique_id, similarity, user_data

# ------------------------
# 6. Test
# ------------------------

query_image = "2__F_Left_thumb_finger.BMP"
unique_id, score, user_info = find_best_match(query_image)

print(f"✅ Match found: {unique_id} (similarity: {score:.4f})")
if user_info:
    print("User data from MongoDB:")
    print(user_info)
else:
    print("No user found for this fingerprint ID in database.")
