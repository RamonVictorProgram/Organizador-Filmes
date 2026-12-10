"use strict";

(function () {
  const movieForm = document.getElementById("movie-form");
  const titleInput = document.getElementById("title-input");
  const ratingInput = document.getElementById("rating-input");
  const submitButton = document.getElementById("submit-button");
  const feedbackEl = document.getElementById("feedback");
  const emptyStateEl = document.getElementById("empty-state");
  const movieListEl = document.getElementById("movie-list");
  const movieCountEl = document.getElementById("movie-count");

  let editingMovieId = null;
  let confirmingDeleteId = null;
  let currentMovies = [];

  function showFeedback(message, type) {
    feedbackEl.textContent = message;
    feedbackEl.className =
      type === "error" ? "feedback feedback-error" : "feedback feedback-success";
  }

  function clearFeedback() {
    feedbackEl.textContent = "";
    feedbackEl.className = "feedback hidden";
  }

  function hasControlCharacters(value) {
    for (let i = 0; i < value.length; i += 1) {
      const code = value.charCodeAt(i);
      if (code < 32 || code === 127 || (code >= 0x80 && code <= 0x9f)) {
        return true;
      }
    }
    return false;
  }

  function parseTitleInput(rawValue) {
    if (typeof rawValue !== "string" || hasControlCharacters(rawValue)) {
      return { ok: false, error: "O título contém caracteres de controle não permitidos." };
    }
    const cleaned = rawValue.trim();
    if (cleaned.length < 1 || cleaned.length > 120) {
      return { ok: false, error: "O título deve ter entre 1 e 120 caracteres." };
    }
    return { ok: true, value: cleaned };
  }

  function parseRatingInput(rawValue) {
    const trimmed = String(rawValue).trim();
    if (!trimmed) {
      return { ok: false, error: "Informe uma nota entre 0 e 100." };
    }
    const parsed = Number(trimmed);
    if (!Number.isFinite(parsed) || parsed < 0 || parsed > 100) {
      return { ok: false, error: "A nota deve ser um número entre 0 e 100." };
    }
    const parts = trimmed.split(".");
    if (parts.length === 2 && parts[1].length > 1) {
      return { ok: false, error: "A nota deve ter no máximo 1 casa decimal." };
    }
    return { ok: true, value: Number(parsed.toFixed(1)) };
  }

  function formatRating(rating) {
    const value = Number(rating);
    if (!Number.isFinite(value)) {
      return "0/100";
    }
    return (Number.isInteger(value) ? String(value) : value.toFixed(1)) + "/100";
  }

  function extractErrorMessage(data, fallback) {
    if (data && Array.isArray(data.details) && data.details.length > 0) {
      const first = data.details[0];
      if (first && typeof first.message === "string" && first.message) {
        return first.message;
      }
    }
    if (data && typeof data.error === "string" && data.error) {
      return data.error;
    }
    return fallback;
  }

  async function requestJson(url, options) {
    const response = await fetch(url, options);
    let data = null;
    try {
      data = await response.json();
    } catch (_err) {
      data = null;
    }

    if (!response.ok) {
      throw new Error(extractErrorMessage(data, "Erro ao processar a solicitação."));
    }
    return data;
  }

  function updateCount(total) {
    movieCountEl.textContent = total === 1 ? "1 filme" : String(total) + " filmes";
  }

  function createButton(label, className, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.textContent = label;
    button.addEventListener("click", onClick);
    return button;
  }

  function renderMovies(movies) {
    currentMovies = movies;
    updateCount(movies.length);

    if (movies.length === 0) {
      emptyStateEl.classList.remove("hidden");
      movieListEl.replaceChildren();
      return;
    }

    emptyStateEl.classList.add("hidden");
    const fragment = document.createDocumentFragment();

    for (const movie of movies) {
      const li = document.createElement("li");
      li.className = "movie-item";

      const infoDiv = document.createElement("div");
      infoDiv.className = "movie-info";

      const titleSpan = document.createElement("span");
      titleSpan.className = "movie-title";
      titleSpan.textContent = movie.title;

      const ratingSpan = document.createElement("span");
      ratingSpan.className = "rating-badge";
      ratingSpan.textContent = formatRating(movie.rating);

      infoDiv.appendChild(titleSpan);
      infoDiv.appendChild(ratingSpan);

      const actionsDiv = document.createElement("div");
      actionsDiv.className = "movie-actions";

      if (editingMovieId === movie.id) {
        const editInput = document.createElement("input");
        editInput.type = "number";
        editInput.min = "0";
        editInput.max = "100";
        editInput.step = "0.1";
        editInput.value = String(movie.rating);
        editInput.className = "inline-edit-input";
        editInput.setAttribute("aria-label", "Nova nota para " + movie.title);

        const saveBtn = createButton("Salvar", "btn btn-primary btn-small", async () => {
          await handleUpdateRating(movie.id, editInput.value);
        });
        const cancelBtn = createButton("Cancelar", "btn btn-small", () => {
          editingMovieId = null;
          renderMovies(currentMovies);
        });

        actionsDiv.appendChild(editInput);
        actionsDiv.appendChild(saveBtn);
        actionsDiv.appendChild(cancelBtn);
      } else if (confirmingDeleteId === movie.id) {
        const confirmBtn = createButton(
          "Confirmar exclusão",
          "btn btn-danger btn-small",
          async () => {
            await handleDeleteMovie(movie.id);
          }
        );
        const cancelBtn = createButton("Cancelar", "btn btn-small", () => {
          confirmingDeleteId = null;
          renderMovies(currentMovies);
        });

        actionsDiv.appendChild(confirmBtn);
        actionsDiv.appendChild(cancelBtn);
      } else {
        const editBtn = createButton("Editar nota", "btn btn-small", () => {
          confirmingDeleteId = null;
          editingMovieId = movie.id;
          renderMovies(currentMovies);
        });
        const deleteBtn = createButton("Excluir", "btn btn-small", () => {
          editingMovieId = null;
          confirmingDeleteId = movie.id;
          renderMovies(currentMovies);
        });

        actionsDiv.appendChild(editBtn);
        actionsDiv.appendChild(deleteBtn);
      }

      li.appendChild(infoDiv);
      li.appendChild(actionsDiv);
      fragment.appendChild(li);
    }

    movieListEl.replaceChildren(fragment);
  }

  async function loadMovies() {
    try {
      const data = await requestJson("/api/movies", { method: "GET" });
      renderMovies(Array.isArray(data.movies) ? data.movies : []);
    } catch (err) {
      showFeedback(err.message || "Não foi possível carregar os filmes.", "error");
    }
  }

  async function handleCreateMovie(event) {
    event.preventDefault();
    clearFeedback();

    const titleCheck = parseTitleInput(titleInput.value);
    if (!titleCheck.ok) {
      showFeedback(titleCheck.error, "error");
      return;
    }

    const ratingCheck = parseRatingInput(ratingInput.value);
    if (!ratingCheck.ok) {
      showFeedback(ratingCheck.error, "error");
      return;
    }

    submitButton.disabled = true;
    try {
      await requestJson("/api/movies", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: titleCheck.value,
          rating: ratingCheck.value,
        }),
      });
      movieForm.reset();
      editingMovieId = null;
      confirmingDeleteId = null;
      showFeedback("Filme cadastrado com sucesso.", "success");
      await loadMovies();
      titleInput.focus();
    } catch (err) {
      showFeedback(err.message || "Não foi possível cadastrar o filme.", "error");
    } finally {
      submitButton.disabled = false;
    }
  }

  async function handleUpdateRating(movieId, rawRating) {
    clearFeedback();

    const ratingCheck = parseRatingInput(rawRating);
    if (!ratingCheck.ok) {
      showFeedback(ratingCheck.error, "error");
      return;
    }

    try {
      await requestJson("/api/movies/" + encodeURIComponent(String(movieId)), {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rating: ratingCheck.value }),
      });
      editingMovieId = null;
      showFeedback("Nota atualizada com sucesso.", "success");
      await loadMovies();
    } catch (err) {
      showFeedback(err.message || "Não foi possível atualizar a nota.", "error");
    }
  }

  async function handleDeleteMovie(movieId) {
    clearFeedback();
    try {
      await requestJson("/api/movies/" + encodeURIComponent(String(movieId)), {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
      });
      confirmingDeleteId = null;
      showFeedback("Filme excluído com sucesso.", "success");
      await loadMovies();
    } catch (err) {
      showFeedback(err.message || "Não foi possível excluir o filme.", "error");
    }
  }

  movieForm.addEventListener("submit", handleCreateMovie);
  loadMovies();
})();
