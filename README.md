***AI Detective***



An AI-powered detective game developed using Python and Pygame. Players investigate mysterious cases, collect evidence, question suspects, and use AI-powered conversations to discover the truth.



***Project Overview***



AI Detective combines detective gameplay with Artificial Intelligence. The game allows players to explore crime scenes, investigate clues, interact with suspects, and solve cases.



***Features***



\- AI Case Generation: Generate detective cases using Google Gemini.

\- AI Suspect Interrogation:  Interact with suspects through AI-powered conversations.

\- Crime Scene Investigation: Explore scenes and examine available evidence.

\- AI Image Generation: Generate scene images using Cloudflare Workers AI.

\- Evidence Collection: Collect and analyze clues to investigate cases.

\- Interactive Gameplay: Play through a graphical interface built with Pygame.



***Technologies Used***



\- Python

\- Pygame

\- Google Gemini API

\- Cloudflare Workers AI

\- REST APIs

\- JSON


Game Screenshots

Main Menu and Case Introduction
![Screenshot A](screenshots/a.png)
![Screenshot B](screenshots/b.png)

Investigation and Evidence
![Screenshot C](screenshots/c.png)
![Screenshot D](screenshots/d.png)
![Screenshot E](screenshots/e.png)

Suspect Interrogation and Gameplay
![Screenshot F](screenshots/f.png)
![Screenshot G](screenshots/g.png)
![Screenshot H](screenshots/h.png)

Additional Game Screens
![Screenshot I](screenshots/i.png)
![Screenshot J](screenshots/j.png)




***Installation***



**1. Clone the repository**



bash

git clone https://github.com/fatima-amouri/AI\_Detective.git

cd AI\_Detective



**2. Create a virtual environment**



bash

python -m venv .venv



**3. Activate the virtual environment**

**Windows PowerShell:**



powershell

.\\.venv\\Scripts\\Activate.ps1





**4. Install dependencies**



bash

python -m pip install -r requirements.txt





API Configuration



Create a file named `.env` in the project folder.



Add your own API credentials:



env

GEMINI\_API\_KEY=your\_gemini\_api\_key

CLOUDFLARE\_ACCOUNT\_ID=your\_cloudflare\_account\_id

CLOUDFLARE\_API\_TOKEN=your\_cloudflare\_api\_token



Replace the example values with your own credentials.



Important: Never upload your `.env` file or API keys to GitHub.



The game can use local image assets when Cloudflare image generation is unavailable. Gemini-powered features require a valid Gemini API key.



***How to Run***



Run the following command from the project folder:

bash

python main\_ai\_integrated.py



***Project Structure***



text

AI\_Detective/

│

├── ai\_suspects.py

├── cloudflare\_images.py

├── detective\_icons.py

├── main\_ai\_integrated.py

├── requirements.txt

├── settings.json

├── README.md

├── .gitignore

└── .env (local only - not uploaded to GitHub)



***Developer***



Developed as a Python and Artificial Intelligence project.



GitHub: (https://github.com/fatima-amouri)



