
import streamlit as st
import requests

token = st.secrets["TMDB_READ_ACCESS_TOKEN"]

url = "https://api.themoviedb.org/3/search/movie"

headers = {
    "Authorization": f"Bearer {token}",
    "accept": "application/json"
}

params = {
    "query": "Toy Story",
    "year": 1995
}

response = requests.get(
    url,
    headers=headers,
    params=params,
    timeout=15
)

print("Status:", response.status_code)

if response.status_code == 200:
    data = response.json()

    for movie in data["results"][:3]:
        print("Tên phim:", movie["title"])
        print("Poster:", movie["poster_path"])
else:
    print(response.text)
