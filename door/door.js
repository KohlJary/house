// The visitor door's page. The conversation lives here, in this tab, and goes back
// with each turn; the house keeps none of it.
(function () {
  "use strict";
  var history = [];
  var talk = document.getElementById("talk");
  var form = document.getElementById("say");
  var msg = document.getElementById("msg");
  var send = document.getElementById("send");
  var closed = document.getElementById("closed");
  var own = document.getElementById("own");
  var name = "the daemon";

  function line(who, text, extra) {
    var p = document.createElement("p");
    p.className = "line " + who + (extra ? " " + extra : "");
    p.textContent = text;  // text only: nothing a visitor or the model writes becomes markup
    talk.appendChild(p);
    p.scrollIntoView({ block: "end", behavior: "smooth" });
    return p;
  }

  function shut(why) {
    closed.textContent = why;
    closed.hidden = false;
    form.hidden = true;
    own.classList.add("now");
  }

  fetch("/status").then(function (r) { return r.json(); }).then(function (s) {
    if (s.download_url) document.getElementById("download").href = s.download_url;
    if (s.daemon_name) {
      name = s.daemon_name;
      document.getElementById("title").textContent = "Talk with " + name;
      document.title = "Talk with " + name;
      msg.placeholder = "Say hello to " + name;
    }
    if (s.max_message_chars) msg.maxLength = s.max_message_chars;
    if (!s.open) shut("The door's closed right now. You can still get a house of your own.");
  }).catch(function () { shut("The door's closed right now."); });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    var text = msg.value.trim();
    if (!text) return;
    send.disabled = true;
    msg.value = "";
    line("visitor", text);
    var waiting = line("daemon", name + " is thinking...", "waiting");
    fetch("/turn", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, history: history })
    }).then(function (r) { return r.json(); }).then(function (r) {
      waiting.remove();
      if (!r.ok) {
        shut(r.closed || "The door's closed right now.");
        return;
      }
      line("daemon", r.reply);
      history.push({ role: "visitor", text: text }, { role: "daemon", text: r.reply });
      if (r.turns_left <= 0) shut("That's the end of this visit. Thanks for knocking.");
      else if (r.turns_left === 1) closed.textContent = "One more message in this visit.", closed.hidden = false;
    }).catch(function () {
      waiting.remove();
      shut("Nobody's answering right now. Try again in a bit.");
    }).then(function () { send.disabled = false; msg.focus(); });
  });

  msg.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); }
  });
})();
