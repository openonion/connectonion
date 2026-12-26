// One press of the glasses' button, one question, one picture. Nothing is heard or photographed without the press.
import {ADDRESS, TOKEN, GOES_TO} from "./settings.js"

const TOLD = "told-who-gets-the-picture"
const SILENCE = 15000 // ms to start speaking after the press
const TRIES = 75 // the computer holds each request open for up to 8 seconds, so about 10 minutes

export function start(session) {
  let busy = false

  const say = (text) => session.speaker.speak(text)

  async function send(body) {
    const answer = await fetch(ADDRESS, {
      method: "POST",
      headers: {"Content-Type": "application/json", Authorization: `Bearer ${TOKEN}`},
      body: JSON.stringify(body),
    })
    if (!answer.ok) throw new Error(`the computer answered ${answer.status}`)
    return (await answer.json()).say
  }

  function listen() {
    return new Promise((resolve) => {
      const done = (text) => {
        stop()
        clearTimeout(timer)
        resolve(text)
      }
      const stop = session.transcription.on(({text, isFinal}) => {
        if (isFinal && text.trim()) done(text.trim())
      })
      const timer = setTimeout(() => done(""), SILENCE)
    })
  }

  async function picture() {
    const taken = await session.camera.takePhoto({sound: true, saveToGallery: false})
    const bytes = await session.blob.bytes(taken.key)
    await session.blob.delete(taken.key)
    let text = ""
    for (let at = 0; at < bytes.length; at += 8192) text += String.fromCharCode(...bytes.subarray(at, at + 8192))
    return btoa(text)
  }

  async function ask() {
    if (!(await session.storage.get(TOLD))) {
      await say(`When you ask, your question and one picture go to ${GOES_TO}. People near you may be in the picture. Press again to ask.`)
      await session.storage.set(TOLD, "yes")
      return
    }
    await say("Yes?")
    const question = await listen()
    if (!question) return say("I heard nothing.")
    await say("Taking a picture.")
    const id = crypto.randomUUID()
    const photo = await picture().catch((error) => {
      console.error(`no picture: ${error}`)
      return undefined
    })
    if (!photo) await say("That did not work. I am asking without a picture.")
    let answer = await send({id, question, photo})
    for (let tried = 1; !answer && tried < TRIES; tried++) answer = await send({id})
    await say(answer || "No answer came.")
  }

  session.input.onButtonPress(async () => {
    if (busy) return
    busy = true
    try {
      await ask()
    } catch (error) {
      console.error(String(error))
      await say("I could not reach your computer.")
    } finally {
      busy = false
    }
  })
}
