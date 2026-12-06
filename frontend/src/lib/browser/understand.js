// What is the student asking for? Port of backend/coursemate/rag/understand.py (no LLM).
import { MAX_REQUESTED_CARDS } from './config.js'

const NUMBER_WORDS = { one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10,
  'a couple of': 2, 'a few': 3, 'a dozen': 12 }
const NUM_ALT = Object.keys(NUMBER_WORDS).sort((a, b) => b.length - a.length).join('|')
const NOUN = String.raw`(?:flash\s*-?\s*cards?|study\s+cards?|cards?|slides?|questions?|q\s*[&/]\s*as?|quiz(?:zes)?|items?)`
const ADJ = String.raw`(?:(?:more|new|other|different|extra|additional|short|good|quick|simple|hard|easy|study|practice|review)\s+)*`
const COUNT = new RegExp(String.raw`\b(\d{1,3}|` + NUM_ALT + String.raw`)\s+` + ADJ + NOUN + String.raw`\b`, 'i')
const SET_NOUN = /\b(?:flash\s*-?\s*cards?|study\s+cards?|cards|slides|quiz(?:zes)?|q\s*[&/]\s*as)\b/i
const CREATE = /\b(?:generate|create|make|build|give|prepare|produce|turn|convert|write|want|need|get|send|show|do)\b/i
const QUIZ_ME = /\b(?:quiz me|test me|drill me|study (?:these|the|this|my) (?:files?|documents?|material))\b/i
const MORE = /\b(?:more|another|again|additional|extra)\b/i
const STRONG_PREP = /\b(?:about|on|regarding|covering|concerning|related to|relating to)\s+(.+)$/i
const WEAK_PREP = /\b(?:for|from|of|in|with)\s+(.+)$/i
const FILE_REFERENCE = new RegExp(
  String.raw`^(?:the|these|those|this|my|our|all|both|each|every|whole|entire|attached|uploaded|\d+|two|three|\s)*` +
  String.raw`(?:files?|documents?|docs?|pdfs?|slides?|lectures?|decks?|material|materials|content|sources?|` +
  String.raw`it|them|everything|all of (?:it|them))\W*$`, 'i')
const FILLER = /\b(?:can|could|would|will|you|u|please|pls|kindly|i|me|us|we|want|need|would like|like|to|some|a|an|the|set|of|more|another|new|just|now|also|for|from|into|in|on|about|with|quick|few|couple|please)\b(?!\*)/gi
const MORE_REQUEST = /^\W*(?:(?:can|could) you\s+|please\s+)*(?:give|make|generate|create|show|send|get)?\s*(?:me\s+|us\s+)?(\d{1,3}|a few|some)?\s*more\b/i
const QUESTION_START = /^\W*(?:what|which|who|whom|whose|when|where|why|how|is|are|was|were|do|does|did|can|could|should|would|will|explain|define|describe|tell)\b/i
const HELP = /^\W*(?:hi|hello|hey|thanks?(?: you)?|thank you|ok(?:ay)?|help|what can you do|what do you do|how (?:do|does) (?:this|it|you) work|who are you|what are you|what is this|how do i use (?:this|you))\W*$|\bwhat can you do\b|\bhow (?:do|does) this (?:app )?work\b/i

const g = (re) => new RegExp(re.source, re.flags.includes('g') ? re.flags : re.flags + 'g')

function count(text) {
  const m = COUNT.exec(text)
  if (!m) return null
  const raw = m[1].toLowerCase()
  return /^\d+$/.test(raw) ? parseInt(raw, 10) : NUMBER_WORDS[raw]
}

function searchFrom(re, text, start) {
  const m = re.exec(text.slice(start))
  return m ? m[1] : null
}

function topicAfterNoun(text) {
  const ends = [COUNT, SET_NOUN, QUIZ_ME].map((re) => { const m = re.exec(text); return m ? m.index + m[0].length : null })
    .filter((x) => x !== null)
  const anchor = ends.length ? Math.min(...ends) : 0
  for (const [re, start] of [[STRONG_PREP, anchor], [WEAK_PREP, anchor], [STRONG_PREP, 0]]) {
    const found = searchFrom(re, text, start)
    if (found) return found
  }
  return ''
}

function cleanTopic(topic) {
  topic = topic.trim().replace(/^(?:(?:the|a|an|my|our)\s+)+/i, '')
  topic = topic.replace(/^(?:topic|subject|idea|concept)s?\s+(?:of\s+)?/i, '')
  topic = topic.replace(/\s*\b(?:please|pls|thanks?|thank you)\b\s*/gi, ' ')
  return topic.trim().replace(/^[\s?.!,:;"']+|[\s?.!,:;"']+$/g, '').trim()
}

function residual(text) {
  text = text.replace(g(COUNT), ' ').replace(g(QUIZ_ME), ' ')
  for (const re of [SET_NOUN, CREATE, FILLER]) text = text.replace(g(re), ' ')
  text = text.replace(/\b(?:questions?|items?)\b/gi, ' ')
  return text.split(/\s+/).filter(Boolean).join(' ').replace(/^[\s?.!,:;]+|[\s?.!,:;]+$/g, '')
}

export function parse(input) {
  const text = (input || '').split(/\s+/).filter(Boolean).join(' ')
  if (!text) return { kind: 'question', text, topic: '', count: null, more: false, clamped_from: null }
  if (HELP.test(text)) return { kind: 'help', text, topic: '', count: null, more: false, clamped_from: null }

  let n = count(text)
  const moreRequest = MORE_REQUEST.exec(text)
  if (n === null && moreRequest && moreRequest[1]) {
    const raw = moreRequest[1].toLowerCase()
    n = /^\d+$/.test(raw) ? parseInt(raw, 10) : (NUMBER_WORDS[raw] ?? null)
  }
  const nounRequest = SET_NOUN.test(text) && (CREATE.test(text) || !(QUESTION_START.test(text) || text.includes('?')))
  const isSet = QUIZ_ME.test(text) || n !== null || !!moreRequest || nounRequest
  if (!isSet) return { kind: 'question', text, topic: text, count: null, more: false, clamped_from: null }

  let clamped = null
  if (n !== null && n > MAX_REQUESTED_CARDS) { clamped = n; n = MAX_REQUESTED_CARDS }
  if (n !== null) n = Math.max(1, n)
  const more = MORE.test(text)

  let topic = cleanTopic(topicAfterNoun(text))
  if (topic && FILE_REFERENCE.test(topic)) {
    topic = ''
  } else if (!topic) {
    topic = cleanTopic(residual(text))
    if (new RegExp(String.raw`^(?:\d+|` + Object.keys(NUMBER_WORDS).join('|') + ')$', 'i').test(topic)) topic = ''
    else if (topic && FILE_REFERENCE.test(topic)) topic = ''
  }
  if (more && ['it', 'this', 'that', 'them', 'these', 'those'].includes(topic.toLowerCase())) topic = ''
  return { kind: topic ? 'topic_set' : 'file_set', text, topic, count: n, more, clamped_from: clamped }
}
