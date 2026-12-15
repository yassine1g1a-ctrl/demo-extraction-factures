// Écran de contrôle : dépôt de plusieurs factures avec suivi, et lien entre un champ et son surlignage.
(() => {
  "use strict";

  // --- Dépôt -----------------------------------------------------------------------------------
  const depot = document.getElementById("depot");
  if (depot) {
    const entree = document.getElementById("fichiers");
    const liste = document.getElementById("envois");
    const bilan = document.getElementById("bilan");
    let enCours = false;

    const ligne = (nom) => {
      const li = document.createElement("li");
      li.className = "attente";
      li.innerHTML = "<span></span><span>En attente</span>";
      li.firstChild.textContent = nom;
      liste.appendChild(li);
      return li;
    };
    const etat = (li, classe, texte) => { li.className = classe; li.lastChild.textContent = texte; };

    async function envoyer(fichiers) {
      const pdfs = [...fichiers].filter((f) => f.type === "application/pdf" || f.name.toLowerCase().endsWith(".pdf"));
      if (!pdfs.length || enCours) return;
      enCours = true;
      liste.textContent = ""; bilan.textContent = "";
      const lignes = pdfs.map((f) => ligne(f.name));
      let valides = 0, aVerifier = 0, echecs = 0;
      for (let i = 0; i < pdfs.length; i++) {
        etat(lignes[i], "encours", "Lecture");
        const corps = new FormData();
        corps.append("file", pdfs[i]);
        try {
          const r = await fetch("/documents", { method: "POST", body: corps });
          const json = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(json.detail || `Erreur ${r.status}`);
          if (json.statut === "auto_valide") { valides++; etat(lignes[i], "ok", "Validée"); }
          else { aVerifier++; etat(lignes[i], "ko", "À vérifier"); }
        } catch (e) {
          echecs++; etat(lignes[i], "ko", e.message);
        }
      }
      const morceaux = [`${valides} validée${valides > 1 ? "s" : ""}`, `${aVerifier} à vérifier`];
      if (echecs) morceaux.push(`${echecs} en échec`);
      bilan.textContent = `${pdfs.length} facture${pdfs.length > 1 ? "s" : ""} lue${pdfs.length > 1 ? "s" : ""} : ${morceaux.join(", ")}.`;
      enCours = false;
      document.dispatchEvent(new CustomEvent("depot-termine"));
      if (!window.__tournage) setTimeout(() => location.reload(), 1400);
    }

    entree.addEventListener("change", () => envoyer(entree.files));
    ["dragenter", "dragover"].forEach((t) => depot.addEventListener(t, (e) => { e.preventDefault(); depot.classList.add("survol"); }));
    ["dragleave", "drop"].forEach((t) => depot.addEventListener(t, (e) => { e.preventDefault(); depot.classList.remove("survol"); }));
    depot.addEventListener("drop", (e) => envoyer(e.dataTransfer.files));
    window.__envoyer = envoyer;
  }

  // --- Champ <-> surlignage -----------------------------------------------------------------------
  const feuille = document.getElementById("feuille");
  if (feuille) {
    const allumer = (champ, oui) => {
      document.querySelectorAll(`[data-champ="${champ}"]`).forEach((el) => el.classList.toggle("actif", oui));
    };
    document.querySelectorAll(".champ[data-champ], .surligne[data-champ]").forEach((el) => {
      el.addEventListener("mouseenter", () => allumer(el.dataset.champ, true));
      el.addEventListener("mouseleave", () => allumer(el.dataset.champ, false));
    });
  }
})();
