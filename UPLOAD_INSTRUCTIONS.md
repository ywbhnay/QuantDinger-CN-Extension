# 1. Create the repository and get the HTTPS URL
# 2. Replace <TOKEN> with your GitHub Personal Access Token
# 3. Run the following commands

git init
git branch -M main
git add .
git commit -m "Initial commit: A-Stock AI Extension"

# 4. Push to GitHub
git remote add origin https://<TOKEN>@github.com/ywbhnay/QuantDinger-CN-Extension.git
git push -u origin main
