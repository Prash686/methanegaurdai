import { initializeApp } from
"https://www.gstatic.com/firebasejs/12.2.1/firebase-app.js";

import { getAuth } from
"https://www.gstatic.com/firebasejs/12.2.1/firebase-auth.js";

const firebaseConfig = {
    apiKey: "AIzaSyCg_VvKU0C50ha-YKC8RDcAp8rrVTjDbFU",
    authDomain: "methanegaurd-ai.firebaseapp.com",
    projectId: "methanegaurd-ai",
    storageBucket: "methanegaurd-ai.firebasestorage.app",
    messagingSenderId: "1058589996650",
    appId: "1:1058589996650:web:fb7a343027f289cc41fc13"
};

const app = initializeApp(firebaseConfig);

export const auth = getAuth(app);