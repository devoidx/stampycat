import { useCallback, useEffect, useState } from 'react'
import {
  Alert, AlertIcon, Box, Button, Heading, HStack, Input, Link, Progress, Stack, Stat, StatGroup, StatHelpText,
  StatLabel, StatNumber, Text, useToast,
} from '@chakra-ui/react'
import { api } from '../api.js'

export default function ColnectPage() {
  const toast = useToast()
  const [usage, setUsage] = useState(null)
  const [status, setStatus] = useState(null)
  const [checking, setChecking] = useState(false)
  const [confirmText, setConfirmText] = useState('')

  const load = useCallback(() => api.colnectUsage().then(setUsage).catch((e) => toast({ status: 'error', title: e.message })), [toast])
  useEffect(() => { load() }, [load])

  const check = async () => {
    setChecking(true)
    try { setStatus(await api.colnectStatus()); load() } finally { setChecking(false) }
  }
  const clearStored = async () => {
    if (!window.confirm('Forget stored Colnect results? Your stamps keep their Colnect details; new lookups will use requests again.')) return
    const r = await api.colnectClearStored()
    toast({ status: 'success', title: `Cleared ${r.stored_responses_deleted} stored results` })
    load()
  }
  const purge = async () => {
    try {
      const r = await api.colnectPurge(confirmText)
      toast({ status: 'success', title: 'All Colnect data removed',
        description: `${r.fields_cleared} fields cleared on ${r.items_changed} stamps; ${r.stored_responses_deleted ?? 0} stored results deleted.` })
      setConfirmText(''); load()
    } catch (e) { toast({ status: 'error', title: e.message }) }
  }

  if (!usage) return null
  if (!usage.enabled) {
    return <Alert status="info"><AlertIcon />Colnect isn't configured. Set COLNECT_APP_ID and COLNECT_API_KEY in .env to enable it.</Alert>
  }
  const limit = usage.daily_limit
  return (
    <Stack spacing={6} maxW="3xl">
      <Heading size="md">Colnect</Heading>

      <StatGroup borderWidth="1px" borderRadius="md" p={4}>
        <Stat>
          <StatLabel>Requests today (UTC)</StatLabel>
          <StatNumber>{usage.requests_today}{limit ? ` / ${limit}` : ''}</StatNumber>
          <StatHelpText>{limit ? 'Lookups stop before the limit' : 'No daily limit set (COLNECT_DAILY_LIMIT)'}</StatHelpText>
        </Stat>
        <Stat>
          <StatLabel>Stored stamp records</StatLabel>
          <StatNumber>{usage.stored.stamp_records}</StatNumber>
          <StatHelpText>Reused without requests</StatHelpText>
        </Stat>
        <Stat>
          <StatLabel>Stored lists</StatLabel>
          <StatNumber>{usage.stored.lists}</StatNumber>
          <StatHelpText>{usage.lists_kept_forever ? 'Kept until cleared' : 'Refreshed after a day at most'}</StatHelpText>
        </Stat>
      </StatGroup>
      {limit > 0 && <Progress value={Math.min(100, (100 * usage.requests_today) / limit)} size="sm" borderRadius="md"
        colorScheme={usage.requests_today >= limit * 0.8 ? 'orange' : 'blue'} />}
      <Text fontSize="xs" color="gray.500">
        Counts only requests this app sent. Colnect's own count (on your Colnect account) also includes anything else using your key.
      </Text>

      <HStack>
        <Button size="sm" onClick={check} isLoading={checking}>Check connection</Button>
        {status && (status.ok
          ? <Text fontSize="sm" color="green.400">Key works.</Text>
          : <Text fontSize="sm" color="red.400">{status.error}</Text>)}
      </HStack>
      <Text fontSize="xs" color="gray.500">Checking uses one request.</Text>

      <Box borderWidth="1px" borderRadius="md" p={4}>
        <Heading size="sm" mb={1}>Clear stored results</Heading>
        <Text fontSize="sm" mb={3}>Forget stored Colnect responses so the next lookups fetch fresh data. Stamps keep the Colnect details already added to them.</Text>
        <Button size="sm" onClick={clearStored}>Clear stored results</Button>
      </Box>

      <Box borderWidth="1px" borderColor="red.400" borderRadius="md" p={4}>
        <Heading size="sm" mb={1}>Remove all Colnect data</Heading>
        <Text fontSize="sm" mb={3}>
          Removes everything that came from Colnect: stored results, and the Colnect-sourced catalogue numbers, titles,
          years and values on your stamps. Your own entries and photos stay. Colnect's terms require this if your
          licence ends. Affected confirmed stamps go back to review if they lose their title or country.
        </Text>
        <HStack>
          <Input size="sm" maxW="40" placeholder="Type REMOVE" value={confirmText} onChange={(e) => setConfirmText(e.target.value)} />
          <Button size="sm" colorScheme="red" isDisabled={confirmText !== 'REMOVE'} onClick={purge}>Remove all Colnect data</Button>
        </HStack>
      </Box>

      <Text fontSize="xs" color="gray.500">
        <Link href="https://colnect.com/en/stamps" isExternal>Catalog information courtesy of Colnect, an online collectors community.</Link>
      </Text>
    </Stack>
  )
}
