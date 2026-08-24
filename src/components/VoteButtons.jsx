import { useState } from 'react'
import { useStore } from '../store'

/**
 * 👍 / 👎 learning controls for a story.
 *
 * Liking boosts the story (×1.5) and raises its topic weights so similar
 * future stories rank higher; disliking sinks it (×0.5) and lowers the topic
 * weights. Tapping the active vote again removes it (vote 0).
 *
 * `onFindMore` is only wired when the story is liked — the "find more like
 * this" button appears on liked posts.
 */
export function VoteButtons({ story, compact = false }) {
  const vote = useStore((state) => state.vote)
  const findMore = useStore((state) => state.findMore)
  const [finding, setFinding] = useState(false)
  const [notice, setNotice] = useState(null)

  const liked = story.feedback === 1
  const disliked = story.feedback === -1

  async function handleFindMore(event) {
    event.stopPropagation()
    setFinding(true)
    setNotice(null)
    const result = await findMore(story.id)
    setFinding(false)
    if (result) {
      setNotice(
        result.queued > 0
          ? `Queued ${result.queued} similar signal${result.queued === 1 ? '' : 's'} for moderation`
          : 'Nothing new found right now',
      )
    }
  }

  return (
    <span className={`vote-group ${compact ? 'vote-group--compact' : ''}`} onClick={(event) => event.stopPropagation()}>
      <button
        type="button"
        className={`vote-btn vote-like ${liked ? 'active' : ''}`}
        onClick={() => vote(story.id, liked ? 0 : 1)}
        title={liked ? 'Remove like' : 'Like — learn more of this'}
        aria-label={liked ? 'Remove like' : 'Like'}
      >
        <span>+</span>
      </button>
      <button
        type="button"
        className={`vote-btn vote-dislike ${disliked ? 'active' : ''}`}
        onClick={() => vote(story.id, disliked ? 0 : -1)}
        title={disliked ? 'Remove dislike' : 'Dislike — show less of this'}
        aria-label={disliked ? 'Remove dislike' : 'Dislike'}
      >
        <span>−</span>
      </button>
      {liked && (
        <button
          type="button"
          className={`find-more-btn ${finding ? 'working' : ''}`}
          onClick={handleFindMore}
          disabled={finding}
          title="Search for similar stories now"
        >
          <span>{finding ? '◌' : '◈'}</span>
          <small>{finding ? 'SEARCHING' : 'MORE LIKE THIS'}</small>
        </button>
      )}
      {notice && <span className="vote-notice">{notice}</span>}
    </span>
  )
}
