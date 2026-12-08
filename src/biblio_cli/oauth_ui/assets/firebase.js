import { initializeApp } from "https://www.gstatic.com/firebasejs/13.4.0/firebase-app.js";
import {
    GoogleAuthProvider,
    browserSessionPersistence,
    getRedirectResult,
    initializeAuth,
    browserPopupRedirectResolver,
    signInWithRedirect,
} from "https://www.gstatic.com/firebasejs/13.4.0/firebase-auth.js";

const form = document.getElementById("approve");
const button = document.getElementById("google-login");
const error = document.getElementById("identity-error");
const app = initializeApp({
    apiKey: form.dataset.firebaseKey,
    authDomain: window.location.host,
    projectId: form.dataset.firebaseProject,
});
const auth = initializeAuth(app, {
    persistence: browserSessionPersistence,
    popupRedirectResolver: browserPopupRedirectResolver,
});
const provider = new GoogleAuthProvider();
provider.setCustomParameters({ prompt: "select_account" });

function showFailure(failure) {
    const messages = {
        "auth/web-storage-unsupported": "Le navigateur ne permet pas de reprendre cette connexion Google.",
        "auth/unauthorized-domain": "Le domaine Biblio doit être autorisé dans Firebase.",
    };
    error.textContent = messages[failure.code] ?? "Google n’a pas pu terminer la connexion. Réessaie.";
    button.disabled = false;
}

button.addEventListener("click", async () => {
    button.disabled = true;
    error.textContent = "";
    try {
        await signInWithRedirect(auth, provider);
    } catch (failure) {
        showFailure(failure);
    }
});

try {
    const result = await getRedirectResult(auth);
    if (result) {
        document.getElementById("identity-token").value = await result.user.getIdToken();
        form.requestSubmit();
    } else {
        button.disabled = false;
    }
} catch (failure) {
    showFailure(failure);
}
