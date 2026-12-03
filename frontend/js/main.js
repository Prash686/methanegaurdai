/* =========================================
   METHANEGUARD AI - MAIN NAVIGATION
========================================= */

import {
    onAuthStateChanged,
    signOut
} from "https://www.gstatic.com/firebasejs/12.2.1/firebase-auth.js";

import { auth } from "./firebase-config.js";


/* =========================================
   AUTHENTICATION CHECK
========================================= */

onAuthStateChanged(auth, (user) => {

    if (!user) {

        window.location.href = "./index.html";

        return;
    }

});


/* =========================================
   LOGOUT
========================================= */

const logoutBtn =
    document.getElementById("logoutBtn");


if (logoutBtn) {

    logoutBtn.addEventListener(
        "click",
        async () => {

            try {

                await signOut(auth);

                window.location.href =
                    "./index.html";

            } catch (error) {

                console.error(
                    "Logout error:",
                    error
                );

                alert(
                    "Unable to logout. Please try again."
                );

            }

        }
    );

}


/* =========================================
   ACTIVE NAVIGATION
========================================= */

const navItems =
    document.querySelectorAll(".nav-item");


const currentPage =
    window.location.pathname
        .split("/")
        .pop();


navItems.forEach((item) => {

    const link =
        item.getAttribute("href");

    if (!link || link === "#") {
        return;
    }


    const targetPage =
        link.split("/").pop();


    /*
       main.html वर Home active
       कारण Home dashboard.html ला जातो.
    */

    if (
        currentPage === "main.html" &&
        targetPage === "dashboard.html"
    ) {

        item.classList.add("active");

        return;
    }


    /*
       बाकी pages साठी
       current page active करा.
    */

    if (
        currentPage === targetPage
    ) {

        navItems.forEach((nav) => {
            nav.classList.remove("active");
        });

        item.classList.add("active");
    }

});